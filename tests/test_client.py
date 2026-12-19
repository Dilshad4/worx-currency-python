import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

from worx_currency import WorxClient, WorxError

RATES = {"rates": [{"currency": "EUR", "price": 1.25}, {"currency": "NOK", "price": 0.8}, {"currency": "IQD", "price": 1500}]}


class Api(BaseHTTPRequestHandler):
    calls = []
    responses = {}

    def _answer(self):
        length = int(self.headers.get("Content-Length") or 0)
        Api.calls.append((self.command, self.path, self.rfile.read(length), dict(self.headers)))
        queue = Api.responses[(self.command, self.path)]
        status, body, headers = queue.pop(0) if len(queue) > 1 else queue[0]
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    do_GET = do_POST = do_DELETE = _answer

    def log_message(self, *args):
        pass


def ok(data):
    return (200, {"success": True, "data": data}, {})


def failed(status, code, headers=None):
    return (status, {"success": False, "error": {"code": code, "message": "m", "details": "d"}}, headers or {})


class ClientTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), Api)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        Api.calls, Api.responses = [], {("GET", "/rates"): [ok(RATES)]}
        self.client = WorxClient("secret", base_url=f"http://127.0.0.1:{self.server.server_port}")
        sleep = mock.patch("worx_currency.client.time.sleep")
        self.sleep = sleep.start()
        self.addCleanup(sleep.stop)

    def error(self, call):
        with self.assertRaises(WorxError) as caught:
            call()
        return caught.exception

    def test_sends_token_and_caches(self):
        self.client.get_rates()["rates"].clear()  # Changing a result must not change the cache
        self.assertEqual(self.client.get_rates(), RATES)
        self.assertEqual(len(Api.calls), 1)
        self.assertEqual(Api.calls[0][3]["Authorization"], "Bearer secret")

    def test_cache_can_be_turned_off(self):
        self.client._cache_ttl = 0
        self.client.get_rates()
        self.client.get_rates()
        self.assertEqual(len(Api.calls), 2)

    def test_convert(self):
        self.assertAlmostEqual(self.client.convert(100, "usd", "IQD"), 150000)
        self.assertAlmostEqual(self.client.convert(100, "USD", "EUR"), 80)  # 1 EUR = 1.25 USD
        self.assertAlmostEqual(self.client.convert(80, "EUR", "IQD"), 150000)
        self.assertAlmostEqual(self.client.convert(10, "NOK", "USD"), 0.8)  # Quoted per 10
        Api.responses[("GET", "/rates/GBP")] = [ok({"currency": {"price": 2}})]
        self.assertAlmostEqual(self.client.convert(1, "GBP", "USD"), 2)  # Not on the watch list

    def test_plan_error_is_not_retried(self):
        Api.responses[("GET", "/gold")] = [failed(403, "PLAN_UPGRADE_REQUIRED")]
        error = self.error(self.client.get_gold_prices)
        self.assertEqual((error.code, error.status_code, error.details), ("PLAN_UPGRADE_REQUIRED", 403, "d"))
        self.assertEqual(len(Api.calls), 1)

    def test_rate_limit_gives_retry_after(self):
        Api.responses[("GET", "/gold")] = [failed(429, "RATE_LIMIT_EXCEEDED", {"Retry-After": "42"})]
        self.assertEqual(self.error(self.client.get_gold_prices).retry_after, 42)
        self.assertEqual(len(Api.calls), 1)

    def test_server_error_is_retried_for_reads_only(self):
        Api.responses[("GET", "/gold")] = [(502, b"<html>", {}), ok({"gold": 1})]
        self.assertEqual(self.client.get_gold_prices(), {"gold": 1})
        Api.calls.clear()
        Api.responses[("POST", "/watched")] = [failed(500, "INTERNAL_SERVER_ERROR")]
        self.error(lambda: self.client.add_watched_currency("eur"))
        self.assertEqual([call[2] for call in Api.calls], [b'{"currency": "EUR"}'])

    def test_watch_list_change_clears_cache(self):
        Api.responses[("DELETE", "/watched?currency=EUR")] = [ok({})]
        self.client.get_rates()
        self.client.remove_watched_currency("EUR")
        self.client.get_rates()
        self.assertEqual(len(Api.calls), 3)

    def test_redirect_is_not_followed(self):
        Api.responses[("GET", "/gold")] = [(302, b"", {"Location": "/rates"})]
        self.assertEqual(self.error(self.client.get_gold_prices).code, "INVALID_RESPONSE")
        self.assertEqual(len(Api.calls), 1)

    def test_network_error_and_missing_token(self):
        client = WorxClient("t", base_url="http://127.0.0.1:1", timeout=1, retries=0)
        self.assertEqual(self.error(client.get_rates).code, "NETWORK_ERROR")
        with self.assertRaises(ValueError):
            WorxClient("")


if __name__ == "__main__":
    unittest.main()
