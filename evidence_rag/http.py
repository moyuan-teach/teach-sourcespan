"""Loopback workbench and authenticated JSON API."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import sqlite3
import threading

from .contracts import Problem, checked, integer, name
from .service import Library

WEB = Path(__file__).with_name("web")
STATIC = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/app.css": ("app.css", "text/css")}


class Server(ThreadingHTTPServer):
    request_queue_size = 32

    def __init__(self, address, library: Library, demo=None):
        if demo and address[0] != "127.0.0.1":
            raise Problem("演示环境只允许回环地址。")
        self.library = library
        self.demo = demo
        self.slots = threading.BoundedSemaphore(12)
        super().__init__(address, Handler)

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            try:
                request.sendall(b"HTTP/1.0 503 Busy\r\nContent-Length: 0\r\n\r\n")
            finally:
                self.shutdown_request(request)
            return
        super().process_request(request, client_address)

    def process_request_thread(self, *args):
        try:
            super().process_request_thread(*args)
        finally:
            self.slots.release()


class Handler(BaseHTTPRequestHandler):
    server_version = "EvidenceRAG"
    sys_version = ""
    timeout = 12

    def log_message(self, *args):
        pass  # Request paths, queries and credentials do not belong in logs.

    def send_body(self, code, data, mime="application/json"):
        if mime == "application/json":
            data = json.dumps(data, ensure_ascii=False, allow_nan=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; frame-ancestors 'none'; object-src 'none'; "
                         "base-uri 'none'; form-action 'self'; connect-src 'self'")
        self.end_headers()
        self.wfile.write(data)

    def body(self):
        if self.headers.get_content_type() != "application/json":
            raise Problem("请求需要 application/json。", 415)
        lengths = self.headers.get_all("Content-Length") or []
        if self.headers.get("Transfer-Encoding") or len(lengths) != 1 or not re.fullmatch(r"\d{1,9}", lengths[0]):
            raise Problem("请求长度无效。")
        size = int(lengths[0])
        if size > 1_000_000:
            raise Problem("请求过大，请拆分导入。", 413)
        try:
            raw = self.rfile.read(size)
            if len(raw) != size:
                raise Problem("请求不完整。")
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeError, ValueError, RecursionError) as exc:
            raise Problem("无法解析 JSON。") from exc
        if not isinstance(data, dict):
            raise Problem("请提供 JSON 对象。")
        return data

    def api(self):
        app = self.server.library
        store = app.store
        route = self.command, self.path
        if route == ("GET", "/api/health"):
            with store.connect() as db:
                db.execute("SELECT 1 FROM tenants LIMIT 1").fetchone()
            return {"ok": True, "demo": bool(self.server.demo)}
        if self.server.demo and route == ("POST", "/api/demo/session"):
            persona = name(checked(self.body(), "persona").get("persona"))
            if persona in self.server.demo:
                return {"token": self.server.demo[persona]}
            raise Problem("演示身份不存在。", 404)

        auth = self.headers.get_all("Authorization") or []
        if len(auth) != 1 or not auth[0].startswith("Bearer "):
            raise Problem("需要访问令牌。", 401)
        user = store.authenticate(auth[0][7:])
        if route == ("GET", "/api/me"):
            return {"tenant": user.tenant, "name": user.name, "role": user.role,
                    "embedding": app.provider.embedding or "local-v1",
                    "selector": app.provider.selector or "extractive"}
        if route == ("GET", "/api/documents"):
            return {"items": store.listing(user)}
        if route == ("GET", "/api/history"):
            return {"items": store.history(user)}
        if route == ("GET", "/api/traces"):
            return {"items": store.traces(user)}
        if route == ("POST", "/api/documents"):
            return app.ingest(user, [self.body()])[0]
        if route == ("POST", "/api/ingest"):
            return {"items": app.ingest(user, checked(self.body(), "documents").get("documents"))}
        if route == ("POST", "/api/query"):
            return app.query(user, self.body())
        if route == ("POST", "/api/evaluate"):
            return app.evaluate(user, self.body())
        if route == ("POST", "/api/drill"):
            checked(self.body(), "")
            return app.drill(user)
        match = re.fullmatch(r"/api/documents/([^/]+)(?:/(restore|versions/([0-9]{1,9})))?", self.path)
        if match:
            key, action, version = match.groups()
            if self.command == "GET" and action != "restore":
                return store.document(user, key, int(version) if version else None)
            if self.command == "DELETE" and not action:
                data = checked(self.body(), "expected_version")
                return store.delete(user, key, integer(data.get("expected_version"), 1))
            if self.command == "POST" and action == "restore":
                return app.restore(user, key, self.body())
        raise Problem("接口不存在。", 404)

    def dispatch(self):
        try:
            hosts = self.headers.get_all("Host") or []
            origins = self.headers.get_all("Origin") or []
            port = self.server.server_port
            if (len(hosts) != 1 or hosts[0] not in (f"127.0.0.1:{port}", f"localhost:{port}")
                    or (origins and origins != ["http://" + hosts[0]])
                    or self.headers.get("Sec-Fetch-Site") == "cross-site"):
                raise Problem("仅接受本机同源访问。", 403)
            if self.command == "GET" and self.path in STATIC:
                filename, mime = STATIC[self.path]
                return self.send_body(200, (WEB / filename).read_bytes(), mime)
            self.send_body(200, self.api())
        except Problem as exc:
            self.send_body(exc.status, {"error": str(exc)})
        except (TimeoutError, BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except sqlite3.OperationalError:
            self.send_body(503, {"error": "数据库暂不可用，请检查磁盘和写入锁。"})
        except Exception:
            self.send_body(500, {"error": "服务处理失败，请检查本机配置。"})

    do_GET = do_POST = do_DELETE = dispatch
