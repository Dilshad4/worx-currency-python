# WORX Currency SDK for Python

Exchange rates for 17 currencies against the US dollar, plus gold and silver prices in Kurdistan, from the [WORX Exchange API](https://exchange.dilshad.net). Python 3.9 or newer, no other packages needed.

```bash
pip install worx-currency-sdk
```

## Quick start

Create a token in the [dashboard](https://exchange.dilshad.net), then:

```python
from worx_currency import WorxClient

client = WorxClient("your-api-token")

for rate in client.get_rates()["rates"]:
    print(rate["currency"], rate["purchase"], rate["sell"])

eur = client.get_currency("EUR")["currency"]["price"]
dinars = client.convert(100, "USD", "IQD")
```

## How prices are quoted

Prices follow the local market, so they do not all point the same way:

- **EUR, GBP, CHF, KWD, CAD, AUD**: dollars for 1 unit (`1.0685` means 1 EUR = 1.0685 USD)
- **NOK, SEK, DKK**: dollars for 10 units
- **All others**: units for 1 dollar (`1685` means 1 USD = 1685 IQD)

`convert()` takes care of this for you.

## Methods

| Method | Returns |
|---|---|
| `get_rates()` | Latest rates: your watch list, or every currency when it is empty |
| `get_currency(code)` | One currency with recent history and analytics |
| `get_currencies()` | Every currency: watched, available and unavailable |
| `convert(amount, from_currency, to_currency)` | The converted amount, using the middle price |
| `get_gold_prices()` | Gold and silver prices (paid plans) |
| `get_watched_currencies()` | Your watch list |
| `add_watched_currency(code)` / `remove_watched_currency(code)` | The updated watch list summary |
| `clear_cache()` | Nothing; the next call fetches new data |

Results are dictionaries with the same field names as the API.

## Gold and silver

Only on paid plans. The free plan gets the error code `PLAN_UPGRADE_REQUIRED`.

```python
prices = client.get_gold_prices()

prices["gold"]["ounceUsd"]      # World ounce, USD
prices["gold"]["mithqalIqd"]    # [{"karat": 24, "price": ...}, ...], IQD per 5 grams
prices["gold"]["bar995KgUsd"]   # {"buy": ..., "sell": ...}, USD for 1 kg
prices["silver"]["gramIqd"]     # One gram, IQD
```

## Errors

```python
from worx_currency import WorxError

try:
    client.get_gold_prices()
except WorxError as error:
    print(error.code, error.status_code, error.message)
    if error.code == "RATE_LIMIT_EXCEEDED":
        print("Try again in", error.retry_after, "seconds")
```

Common codes: `UNAUTHORIZED`, `NO_ACTIVE_SUBSCRIPTION`, `RATE_LIMIT_EXCEEDED`, `SUBSCRIPTION_LIMIT_EXCEEDED` (daily limit), `PLAN_UPGRADE_REQUIRED`, `CURRENCY_NOT_FOUND`, `WATCH_LIMIT_EXCEEDED`, `NETWORK_ERROR`.

Reads are tried again after network and server errors. A reached rate limit is not, so your program never hangs waiting for it.

## Options

```python
WorxClient("your-api-token", timeout=30, retries=2, cache_ttl=300)
```

Rates and gold prices are kept in memory for `cache_ttl` seconds so repeated calls do not use up your daily limit. Set it to `0` to always fetch.

## License

MIT
