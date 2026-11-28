"""REST API & Glassmorphic Cockpit Server for Shopify Connector.

Serves on Port 8113 with zero external pip dependencies (100% Python standard library).
Engineered by 1nc0gn30 (@1nc0gn30) • NullAI Platform.
"""

from __future__ import annotations

import json
import mimetypes
import os
import queue
import socketserver
import time
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional

from .client import ShopifyClient
from .mcp_server import MCP_TOOLS_DEFINITIONS
from .seo_engine import audit_listing, calculate_margins
from .transpiler import transpile_etsy_to_shopify


_TRUSTED_HOSTS = ("127.0.0.1", "localhost", "::1")

# Max JSON request body: 1 MiB. Anything larger is a 413, never read fully.
_MAX_JSON_BODY = 1_048_576


def _is_trusted_host(value) -> bool:
    """True only for loopback Host headers (DNS-rebinding guard)."""
    if not value:
        return False
    host = str(value).split("@")[-1].split(",")[0].strip()
    if host.startswith("["):
        hostname = host[1:].split("]")[0].lower()
        return hostname in _TRUSTED_HOSTS
    try:
        import ipaddress as _ip
        if _ip.ip_address(host.split(":")[0] if host.count(":") == 1 and "." in host else host).is_loopback:
            return True
    except ValueError:
        pass
    hostname = host.split(":")[0].strip().lower()
    return hostname in _TRUSTED_HOSTS


def _safe_rel(raw: str) -> str:
    """Request path -> safe relative path inside a static dir; '' (index) if it
    tries to climb out with '..' or is absolute. Raw request paths are not normalised."""
    from urllib.parse import unquote
    rel = unquote(str(raw or "")).replace("\\", "/").lstrip("/")
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts) or ":" in (parts[0] if parts else ""):
        return ""
    return "/".join(parts)


def _is_local_origin(origin) -> bool:
    """Browser Origin check. No Origin header = non-browser client (CLI/agent): allowed.
    Otherwise only http(s)://localhost / 127.0.0.1 / [::1] pages may call this API, so a
    random website can't drive the local server from the user's browser (CSRF)."""
    if not origin:
        return True
    from urllib.parse import urlparse
    try:
        u = urlparse(origin)
    except ValueError:
        return False
    return u.scheme in ("http", "https") and u.hostname in ("localhost", "127.0.0.1", "::1")


def _cors_origin(handler) -> str:
    origin = handler.headers.get("Origin")
    return origin if origin and _is_local_origin(origin) else "http://127.0.0.1"


def _read_json_body(handler) -> tuple:
    """Read + parse a JSON POST body with a hard size cap.

    Returns (body_dict, None) on success, or (None, (status, payload)) where
    the caller must send the error response and stop.
    """
    try:
        content_len = int(handler.headers.get("Content-Length") or 0)
    except (TypeError, ValueError):
        content_len = 0
    if content_len < 0:
        content_len = 0
    if content_len > _MAX_JSON_BODY:
        return None, (413, {"error": "Request body too large (max 1 MiB)"})
    try:
        raw = handler.rfile.read(content_len) if content_len else b"{}"
        body = json.loads(raw.decode("utf-8") if raw.strip() else "{}")
    except (UnicodeDecodeError, ValueError):
        return None, (400, {"error": "Malformed JSON body"})
    if not isinstance(body, dict):
        return None, (400, {"error": "JSON body must be an object"})
    return body, None



def _default_bind_host() -> str:
    """Bind address: localhost unless explicitly opted in via $ZOTH_BIND_HOST or
    $HOST (IP literal only; zsh sets HOST to the hostname) or --host."""
    import ipaddress, os
    for var in ("ZOTH_BIND_HOST", "HOST"):
        val = os.environ.get(var, "").strip()
        if val == "localhost":
            return "127.0.0.1"
        if val:
            try:
                ipaddress.ip_address(val)
                return val
            except ValueError:
                pass
    return "127.0.0.1"



class ShopifyCockpitHandler(BaseHTTPRequestHandler):
    """HTTP Request Handler for Shopify Connector REST API & Cockpit."""

    server_version = "ShopifyConnector"

    def log_message(self, format: str, *args: Any) -> None:
        """Silence default stdout logging."""
        return

    def _deny_non_loopback_host(self) -> bool:
        """Reject DNS-rebinding style Host headers with 403. True when denied."""
        if not _is_trusted_host(self.headers.get("Host", "")):
            body = b'{"error": "Forbidden: non-loopback Host header"}'
            self.send_response(403)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return True
        return False

    def _send_cors_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", _cors_origin(self))
        self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Requested-With")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        # No X-Frame-Options on purpose: it cannot express an allowlist and
        # SAMEORIGIN would break the first-party Studio embed on :3000. The
        # CSP frame-ancestors allowlist below is the enforced policy.
        # NOTE: script/style 'unsafe-inline' covers this page's own first-party
        # app logic + init scripts (audited: no eval, no remote code, all
        # scripts same-origin). Google Fonts allowlisted for JetBrains Mono /
        # Space Grotesk webfonts. Product images are local assets only.
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline'; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "img-src 'self' data:; "
            "font-src 'self' data: https://fonts.gstatic.com; "
            "connect-src 'self' http://127.0.0.1:* http://localhost:*; "
            "frame-ancestors 'self' http://127.0.0.1:3000 http://localhost:3000 http://127.0.0.1:* http://localhost:* https://zoth.nullai.tech; "
            "base-uri 'self'; "
            "object-src 'none'",
        )

    def _send_json(self, data: Any, status: int = 200) -> None:
        payload = json.dumps(data, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self._send_cors_headers()
        self.end_headers()
        self.wfile.write(payload)

    def do_OPTIONS(self) -> None:
        if self._deny_non_loopback_host():
            return
        self.send_response(HTTPStatus.NO_CONTENT)
        self._send_cors_headers()
        self.end_headers()

    def do_GET(self) -> None:
        if self._deny_non_loopback_host():
            return
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path.rstrip("/")
        if path == "":
            path = "/"

        # 1. Health Probe
        if path in ("/health", "/api/health"):
            self._send_json({
                "status": "ok",
                "service": "shopify-connector",
                "port": self.server.server_address[1],
                "version": "1.0.0",
                "uptime_seconds": round(time.time() - self.server.start_time, 1),
                "is_configured": self.server.client.is_configured(),
                "shop_domain": self.server.client.shop_domain or "simulation.myshopify.com",
            })
            return

        # 2. Shop Info
        if path == "/api/info":
            info = self.server.client.get_shop_info()
            self._send_json(info)
            return

        # 3. Stats
        if path == "/api/stats":
            stats = dict(self.server.stats)
            stats["active_mcp_tools"] = len(MCP_TOOLS_DEFINITIONS)
            stats["total_products"] = len(self.server.client.search_products("", limit=100))
            stats["is_configured"] = self.server.client.is_configured()
            stats["uptime_seconds"] = round(time.time() - self.server.start_time, 1)
            self._send_json(stats)
            return

        # 4. Products Search
        if path == "/api/products":
            params = urllib.parse.parse_qs(parsed.query)
            q = params.get("q", [""])[0]
            try:
                limit = int(params.get("limit", [20])[0])
            except (TypeError, ValueError):
                return self._send_json({"error": "limit must be an integer"}, status=400)
            limit = max(1, min(200, limit))
            products = self.server.client.search_products(q, limit=limit)
            self.server.stats["searches_performed"] += 1
            self.server.broadcast_sse("catalog_search", {"query": q, "count": len(products)})
            self._send_json({"query": q, "count": len(products), "products": products})
            return

        # 5. Export Catalog
        if path == "/api/export":
            params = urllib.parse.parse_qs(parsed.query)
            fmt = params.get("format", ["json"])[0]
            products = self.server.client.search_products("", limit=200)
            if fmt == "csv":
                csv_lines = ["id,title,handle,vendor,productType,status,tags,totalInventory,price"]
                for p in products:
                    tags_str = ";".join(p.get("tags", []))
                    price = p.get("variants", [{}])[0].get("price", "0.00")
                    csv_lines.append(f'"{p.get("id")}","{p.get("title")}","{p.get("handle")}","{p.get("vendor")}","{p.get("productType")}","{p.get("status")}","{tags_str}",{p.get("totalInventory",0)},"{price}"')
                body = "\n".join(csv_lines).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/csv")
                self.send_header("Content-Disposition", 'attachment; filename="shopify_catalog_export.csv"')
                self.send_header("Content-Length", str(len(body)))
                self._send_cors_headers()
                self.end_headers()
                self.wfile.write(body)
                return
            self._send_json({"export_timestamp": time.time(), "count": len(products), "products": products})
            return

        # 6. Live SSE Telemetry Stream
        if path in ("/api/stream", "/api/events"):
            self._handle_sse()
            return

        # 7. Static Asset Serving
        self._serve_static(path)

    def do_POST(self) -> None:
        if self._deny_non_loopback_host():
            return
        if not _is_local_origin(self.headers.get("Origin")):
            _body = b'{"error": "cross-origin request blocked"}'
            self.send_response(403)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(_body)))
            self.end_headers()
            self.wfile.write(_body)
            return
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path.rstrip("/")

        body, err = _read_json_body(self)
        if err is not None:
            status, payload = err
            self._send_json(payload, status=status)
            return

        def _str(val: Any) -> str:
            return val if isinstance(val, str) else ("" if val is None else str(val))

        if path == "/api/audit":
            tags = body.get("tags", [])
            if isinstance(tags, str):
                tags = [tags]
            if not isinstance(tags, list):
                return self._send_json({"error": "tags must be a list of strings"}, status=400)
            tags = [_str(t) for t in tags]
            title = _str(body.get("title", ""))
            desc = _str(body.get("description", ""))
            handle = _str(body.get("handle", ""))
            res = audit_listing(title, desc, tags, handle)
            self.server.stats["audits_performed"] += 1
            self.server.broadcast_sse("listing_audited", {"title": title, "score": res.get("score")})
            self._send_json(res)
            return

        if path == "/api/profit":
            try:
                retail = float(body.get("retail_price", 0))
                pod = float(body.get("pod_cost", 0))
                ship_ch = float(body.get("shipping_charged", 0))
                ship_co = float(body.get("shipping_cost", 0))
            except (TypeError, ValueError):
                return self._send_json({"error": "price fields must be numeric"}, status=400)
            plan = body.get("plan", "basic")
            if not isinstance(plan, str):
                return self._send_json({"error": "plan must be a string"}, status=400)
            ads = bool(body.get("include_ads", False))
            res = calculate_margins(retail, pod, ship_ch, ship_co, plan, ads)
            self.server.stats["profit_calculations"] += 1
            self.server.broadcast_sse("margin_calculated", {"retail": retail, "net_profit": res.get("net_profit")})
            self._send_json(res)
            return

        if path == "/api/transpile":
            res = transpile_etsy_to_shopify(body)
            self.server.stats["transpiled_kits"] += 1
            self.server.broadcast_sse("transpilation_complete", {"title": res.get("shopify_product", {}).get("title")})
            self._send_json(res)
            return

        if path == "/api/create-draft":
            res = self.server.client.create_draft_product(body)
            if res.get("success"):
                self.server.broadcast_sse("draft_created", {"title": body.get("title")})
            self._send_json(res)
            return

        self._send_json({"error": "Endpoint not found"}, status=404)

    def _handle_sse(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.send_header("Access-Control-Allow-Origin", _cors_origin(self))
        self.end_headers()

        q = self.server.subscribe_sse()
        init_event = f"data: {json.dumps({'type': 'init', 'message': 'Connected to Shopify Connector Live Stream', 'port': self.server.server_address[1]})}\n\n"
        try:
            self.wfile.write(init_event.encode("utf-8"))
            self.wfile.flush()
            while True:
                try:
                    msg = q.get(timeout=10.0)
                    self.wfile.write(msg.encode("utf-8"))
                    self.wfile.flush()
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            self.server.unsubscribe_sse(q)

    def _serve_static(self, path: str) -> None:
        clean_path = _safe_rel(path)
        if not clean_path or clean_path == "":
            clean_path = "index.html"

        file_path = os.path.join(self.server.public_dir, clean_path)
        if not os.path.exists(file_path) or os.path.isdir(file_path):
            file_path = os.path.join(self.server.public_dir, "index.html")

        if not os.path.exists(file_path):
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b"404 Not Found")
            return

        content_type, _ = mimetypes.guess_type(file_path)
        content_type = content_type or "application/octet-stream"

        try:
            with open(file_path, "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self._send_cors_headers()
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(data)
        except Exception as e:
            self.send_response(500)
            self.end_headers()
            self.wfile.write(str(e).encode("utf-8"))


class ShopifyConnectorServer(socketserver.ThreadingMixIn, HTTPServer):
    """Threaded HTTP Server for Shopify Connector Cockpit."""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, host: str, port: int, client: ShopifyClient, public_dir: str):
        self.client = client
        self.public_dir = public_dir
        self.start_time = time.time()
        self.stats = {
            "audits_performed": 0,
            "profit_calculations": 0,
            "transpiled_kits": 0,
            "searches_performed": 0,
        }
        self._sse_subscribers: List[queue.Queue] = []
        super().__init__((host, port), ShopifyCockpitHandler)

    def subscribe_sse(self) -> queue.Queue:
        q = queue.Queue(maxsize=100)
        self._sse_subscribers.append(q)
        return q

    def unsubscribe_sse(self, q: queue.Queue) -> None:
        if q in self._sse_subscribers:
            self._sse_subscribers.remove(q)

    def broadcast_sse(self, event_type: str, data: Dict[str, Any]) -> None:
        payload = json.dumps({"type": event_type, "timestamp": time.time(), "data": data})
        msg = f"data: {payload}\n\n"
        for q in list(self._sse_subscribers):
            try:
                q.put_nowait(msg)
            except queue.Full:
                pass


def run_server(port: int = 8113, public_dir: Optional[str] = None, host: Optional[str] = None) -> None:
    """Entrypoint to run the server."""
    host = host or _default_bind_host()
    pub = public_dir or str(Path(__file__).resolve().parent.parent.parent / "public")
    client = ShopifyClient()
    server = ShopifyConnectorServer(host, port, client, pub)
    print(f"[shopify-connector] Cockpit running on http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()
