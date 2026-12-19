"""WORX Currency Exchange API client. Uses only the standard library."""

from __future__ import annotations

import copy
import json
import time
import urllib.error
import urllib.request
from typing import Any, Dict, Optional, Tuple
from urllib.parse import quote

__version__ = "1.0.0"

DEFAULT_BASE_URL = "https://exchange.dilshad.net/api/v1"

# The market quotes these as dollars for this many units (1 EUR = 1.07 USD, 10 NOK = 0.89 USD).
# Every other currency is quoted as units for one dollar (1 USD = 1685 IQD).
DOLLARS_PER_UNITS = {
    "EUR": 1, "GBP": 1, "CHF": 1, "KWD": 1, "CAD": 1, "AUD": 1,
    "NOK": 10, "SEK": 10, "DKK": 10,
}


class WorxError(Exception):
    """Any failed call. ``code`` is the API's error code, or NETWORK_ERROR / INVALID_RESPONSE."""

    def __init__(
        self,
        message: str,
        code: str,
        status_code: Optional[int] = None,
        details: Optional[str] = None,
        retry_after: Optional[int] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.details = details
        #: Seconds to wait before trying again, when the rate limit was reached
        self.retry_after = retry_after


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """The API never redirects; following one would send the token to another address."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


class WorxClient:
    """
    Args:
        api_token: Your API token from the WORX dashboard.
        timeout: Seconds to wait for each request.
        retries: Extra attempts for reads after a network or server error.
        cache_ttl: Seconds to reuse rates and gold prices. 0 turns the cache off.
        base_url: Only needed for testing.
    """

    def __init__(
        self,
        api_token: str,
        *,
        timeout: float = 30,
        retries: int = 2,
        cache_ttl: float = 300,
        base_url: str = DEFAULT_BASE_URL,
    ) -> None:
        if not api_token:
            raise ValueError("api_token is required")
        self._api_token = api_token
        self._timeout = timeout
        self._retries = retries
        self._cache_ttl = cache_ttl
        self._base_url = base_url.rstrip("/")
        self._cache: Dict[str, Tuple[float, Any]] = {}
        self._opener = urllib.request.build_opener(_NoRedirect)

    # ---- Rates ----

    def get_rates(self) -> Dict[str, Any]:
        """Latest rates: the currencies on your watch list, or all of them when it is empty."""
        return self._cached("/rates")

    def get_currency(self, currency: str) -> Dict[str, Any]:
        """One currency with its latest rate, recent history and analytics."""
        return self._cached(f"/rates/{_code(currency)}")

    def get_currencies(self) -> Dict[str, Any]:
        """Every currency, grouped into watched, available and unavailable."""
        return self._request("GET", "/currencies")

    def convert(self, amount: float, from_currency: str, to_currency: str) -> float:
        """Convert an amount using the middle price (``price``) of both currencies."""
        return amount / self._units_per_dollar(from_currency) * self._units_per_dollar(to_currency)

    # ---- Gold and silver ----

    def get_gold_prices(self) -> Dict[str, Any]:
        """Gold and silver prices. Paid plans only; otherwise raises PLAN_UPGRADE_REQUIRED."""
        return self._cached("/gold")

    # ---- Watch list ----

    def get_watched_currencies(self) -> Dict[str, Any]:
        return self._request("GET", "/watched")

    def add_watched_currency(self, currency: str) -> Dict[str, Any]:
        result = self._request("POST", "/watched", {"currency": _code(currency)})
        self.clear_cache()  # The watch list decides what get_rates returns
        return result

    def remove_watched_currency(self, currency: str) -> Dict[str, Any]:
        result = self._request("DELETE", f"/watched?currency={_code(currency)}")
        self.clear_cache()
        return result

    def clear_cache(self) -> None:
        self._cache.clear()

    # ---- Internals ----

    def _units_per_dollar(self, currency: str) -> float:
        code = _code(currency)
        if code == "USD":  # The base currency is not listed among the rates
            return 1.0
        price = self._price(code)
        return DOLLARS_PER_UNITS[code] / price if code in DOLLARS_PER_UNITS else price

    def _price(self, code: str) -> float:
        for rate in self.get_rates()["rates"]:
            if rate["currency"] == code:
                return rate["price"]
        return self.get_currency(code)["currency"]["price"]

    def _cached(self, path: str) -> Dict[str, Any]:
        entry = self._cache.get(path)
        if entry is None or time.monotonic() >= entry[0]:
            entry = (time.monotonic() + self._cache_ttl, self._request("GET", path))
            if self._cache_ttl > 0:
                self._cache[path] = entry
        return copy.deepcopy(entry[1])

    def _request(self, method: str, path: str, body: Optional[Dict[str, Any]] = None) -> Any:
        attempts = 1 + (self._retries if method == "GET" else 0)
        for attempt in range(attempts):
            try:
                return self._send(method, path, body)
            except WorxError as error:
                temporary = error.code == "NETWORK_ERROR" or (error.status_code or 0) >= 500
                if not temporary or attempt == attempts - 1:
                    raise
            time.sleep(0.5 * 2**attempt)

    def _send(self, method: str, path: str, body: Optional[Dict[str, Any]]) -> Any:
        request = urllib.request.Request(
            self._base_url + path,
            data=None if body is None else json.dumps(body).encode(),
            method=method,
            headers={
                "Authorization": f"Bearer {self._api_token}",
                "Accept": "application/json",
                "Content-Type": "application/json",
                "User-Agent": f"worx-currency-python/{__version__}",
            },
        )
        try:
            with self._opener.open(request, timeout=self._timeout) as response:
                status, headers, raw = response.status, response.headers, response.read()
        except urllib.error.HTTPError as error:
            with error:
                status, headers, raw = error.code, error.headers, error.read()
        except OSError as error:  # Covers URLError, timeouts and dropped connections
            raise WorxError(f"Could not reach the API: {error}", "NETWORK_ERROR") from error

        try:
            payload = json.loads(raw)
        except ValueError:
            payload = None
        if not isinstance(payload, dict):
            payload = {}

        if 200 <= status < 300 and "data" in payload:
            return payload["data"]

        info = payload.get("error")
        if not isinstance(info, dict):
            raise WorxError(f"Unexpected response (HTTP {status})", "INVALID_RESPONSE", status)
        retry_after = headers.get("Retry-After", "")
        raise WorxError(
            info.get("message") or f"HTTP {status}",
            info.get("code") or "HTTP_ERROR",
            status,
            info.get("details"),
            int(retry_after) if retry_after.isdigit() else None,
        )


def _code(currency: str) -> str:
    code = currency.strip().upper()
    if not code:
        raise ValueError("currency is required")
    return quote(code, safe="")
