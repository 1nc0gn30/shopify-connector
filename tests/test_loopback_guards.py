"""Loopback + input-hardening guards for the Shopify Connector HTTP server.

Live-server tests (ephemeral port 18213): Host allowlisting, Origin CSRF gate,
JSON body caps, and malformed-input 400s. Pure-function tests for helpers.
"""
import http.client
import json
import sys
import threading
import time
import unittest
import urllib.request
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from shopify_connector.client import ShopifyClient
from shopify_connector.server import (
    _is_trusted_host,
    ShopifyConnectorServer,
)

GUARD_PORT = 18213


def _raw_request(method, target, host=None, origin=None, body=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", GUARD_PORT, timeout=5.0)
    hdrs = dict(headers or {})
    if host is not None:
        hdrs["Host"] = host
    if origin is not None:
        hdrs["Origin"] = origin
    data = None
    if body is not None:
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
        hdrs["Content-Length"] = str(len(data))
    conn.request(method, target, body=data, headers=hdrs)
    resp = conn.getresponse()
    payload = resp.read()
    conn.close()
    return resp.status, dict(resp.getheaders()), payload


class TestTrustedHost(unittest.TestCase):
    def test_loopback_hosts_allowed(self):
        self.assertTrue(_is_trusted_host("127.0.0.1:18213"))
        self.assertTrue(_is_trusted_host("127.0.0.1"))
        self.assertTrue(_is_trusted_host("localhost:18213"))
        self.assertTrue(_is_trusted_host("[::1]:18213"))

    def test_non_loopback_hosts_denied(self):
        self.assertFalse(_is_trusted_host("evil.example:18213"))
        self.assertFalse(_is_trusted_host("8.8.8.8"))
        self.assertFalse(_is_trusted_host("192.168.1.10:18213"))
        self.assertFalse(_is_trusted_host(""))
        self.assertFalse(_is_trusted_host(None))
        self.assertFalse(_is_trusted_host("127.0.0.1.evil.example"))


class TestLiveGuards(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        client = ShopifyClient()
        cls.server = ShopifyConnectorServer("127.0.0.1", GUARD_PORT, client, "/tmp")
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        time.sleep(0.2)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def test_evil_host_get_403(self):
        status, _, _ = _raw_request("GET", "/health", host="evil.example")
        self.assertEqual(status, 403)

    def test_evil_host_post_403(self):
        status, _, _ = _raw_request(
            "POST", "/api/profit", host="attacker.test",
            body=json.dumps({"retail_price": 40, "pod_cost": 15}),
        )
        self.assertEqual(status, 403)

    def test_evil_origin_post_403(self):
        status, _, _ = _raw_request(
            "POST", "/api/profit", host="127.0.0.1:18213",
            origin="https://evil.example",
            body=json.dumps({"retail_price": 40, "pod_cost": 15}),
        )
        self.assertEqual(status, 403)

    def test_local_origin_post_ok(self):
        status, _, payload = _raw_request(
            "POST", "/api/profit", host="127.0.0.1:18213",
            origin="http://127.0.0.1:18213",
            body=json.dumps({"retail_price": 40, "pod_cost": 15}),
        )
        self.assertEqual(status, 200)
        self.assertIn("net_profit", json.loads(payload.decode()))

    def test_oversized_body_413(self):
        # Server refuses without reading the body, so the client may take a
        # RST mid-send: either a 413 or a transport refusal proves rejection.
        try:
            status, _, _ = _raw_request(
                "POST", "/api/audit", host="127.0.0.1:18213",
                body='{"title": "' + "x" * 1_100_000 + '"}',
            )
        except (BrokenPipeError, ConnectionResetError, OSError):
            import http.client as _hc
            conn = _hc.HTTPConnection("127.0.0.1", 18213, timeout=5.0)
            conn.request("GET", "/health", headers={"Host": "127.0.0.1"})
            self.assertEqual(conn.getresponse().status, 200)
            conn.close()
            return
        self.assertEqual(status, 413)

    def test_malformed_json_400(self):
        status, _, payload = _raw_request(
            "POST", "/api/audit", host="127.0.0.1:18213", body="{not json",
        )
        self.assertEqual(status, 400)
        self.assertIn("error", json.loads(payload.decode()))

    def test_non_dict_json_400(self):
        status, _, _ = _raw_request(
            "POST", "/api/audit", host="127.0.0.1:18213", body="[1,2,3]",
        )
        self.assertEqual(status, 400)

    def test_bad_limit_400(self):
        status, _, _ = _raw_request(
            "GET", "/api/products?limit=abc", host="127.0.0.1:18213",
        )
        self.assertEqual(status, 400)

    def test_bad_profit_fields_400(self):
        status, _, _ = _raw_request(
            "POST", "/api/profit", host="127.0.0.1:18213",
            body=json.dumps({"retail_price": "lots", "pod_cost": 15}),
        )
        self.assertEqual(status, 400)

    def test_bad_plan_400(self):
        status, _, _ = _raw_request(
            "POST", "/api/profit", host="127.0.0.1:18213",
            body=json.dumps({"retail_price": 40, "pod_cost": 15, "plan": 123}),
        )
        self.assertEqual(status, 400)

    def test_bad_tags_400(self):
        status, _, _ = _raw_request(
            "POST", "/api/audit", host="127.0.0.1:18213",
            body=json.dumps({"title": "T", "tags": 42}),
        )
        self.assertEqual(status, 400)

    def test_traversal_serves_spa_fallback(self):
        status, _, payload = _raw_request(
            "GET", "/../../etc/passwd", host="127.0.0.1:18213",
        )
        self.assertEqual(status, 404)
        self.assertNotIn(b"root:", payload)

    def test_health_reports_bound_port(self):
        status, _, payload = _raw_request("GET", "/health", host="127.0.0.1:18213")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(payload.decode())["port"], GUARD_PORT)


if __name__ == "__main__":
    unittest.main()
