"""Use ephemeral loopback ports only. No external API keys or live services."""
from contextlib import contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest

from evidence_rag.contracts import Problem
from evidence_rag.demo import seed
from evidence_rag.http import Server
from evidence_rag.providers import Providers, Unavailable
from evidence_rag.service import Library
from evidence_rag.store import Store


@contextmanager
def serving(server):
    with server:
        thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            thread.join(timeout=5)


def request(port, method, path, token=None, data=None, **headers):
    conn = HTTPConnection("127.0.0.1", port, timeout=3)
    if token:
        headers["Authorization"] = "Bearer " + token
    if data is not None:
        headers.setdefault("Content-Type", "application/json")
    try:
        conn.request(method, "/api/" + path, None if data is None else json.dumps(data), headers)
        response = conn.getresponse()
        return response.status, json.loads(response.read())
    finally:
        conn.close()


class HTTPTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(Path(temp.name) / "demo.sqlite3")
        self.app = Library(self.store)
        self.demo = seed(self.store)
        self.addr = ("127.0.0.1", 0)

    def test_demo_session_and_http_api(self):
        with serving(Server(self.addr, self.app, self.demo)) as port:
            self.assertEqual(request(port, "GET", "health"), (200, {"ok": True, "demo": True}))
            status, result = request(port, "POST", "demo/session", data={"persona": "editor"})
            self.assertEqual(status, 200)
            token = result["token"]
            doc = {"key": "policy", "title": "保养规定", "expected_version": 0,
                   "text": "车床保养周期为十天。", "readers": ["*"]}
            self.assertEqual(request(port, "POST", "documents", token, doc)[1]["version"], 1)
            self.assertEqual(request(port, "POST", "documents", token, doc)[0], 409)
            result = request(port, "POST", "query", token, {"question": "车床保养周期"})[1]
            source = request(port, "GET", "documents/policy", token)[1]
            cite = result["citations"][0]
            self.assertEqual(source["text"][cite["start"]:cite["end"]], cite["quote"])
            self.assertEqual(request(port, "DELETE", "documents/policy", token,
                                     {"expected_version": 1})[1]["version"], 2)
            self.assertEqual(request(port, "GET", "documents/policy", token)[0], 404)
            self.assertEqual(request(port, "POST", "documents/policy/restore", token,
                                     {"version": 1, "expected_version": 2})[1]["version"], 3)
            self.assertEqual(request(port, "GET", "documents/policy/versions/1", token)[1]["text"], doc["text"])

    def test_private_serve_denies_spoofed_identity_and_unsafe_requests(self):
        with self.assertRaises(Problem):
            Server(("0.0.0.0", 0), self.app, self.demo)
        with serving(Server(self.addr, self.app)) as port:
            t = self.demo["wei"]
            for method, path, token, data, status in [
                ("GET", "documents", None, None, 401),
                ("GET", "documents/warehouse", t, None, 404),
                ("GET", "documents/warehouse/versions/1", t, None, 403),
                ("GET", "history", t, None, 403),
                ("POST", "demo/session", None, {"persona": "editor"}, 401),
                ("POST", "documents", t, {}, 403),
                ("POST", "drill", t, {}, 403),
                ("POST", "query", t, {"question": "仓库", "tenant": "orbit"}, 400),
                ("POST", "query", t, {"question": "x", "k": True}, 400),
                ("POST", "query", t, {"question": "\ud800"}, 400),
                ("POST", "query", t, ["refund"], 400),
            ]:
                with self.subTest(path=path, status=status):
                    code, body = request(port, method, path, token, data)
                    self.assertEqual(code, status)
                    self.assertNotIn("EAST-29", str(body))
            self.assertEqual(request(port, "GET", "me", t, Origin="http://unrelated.invalid")[0], 403)
            self.assertEqual(request(port, "GET", "me", t, Host="unrelated.invalid")[0], 403)
            self.assertEqual(request(port, "POST", "query", t, {}, **{"Content-Type": "text/plain"})[0], 415)
            replacement = self.store.issue("atlas", "wei", "reader", rotate=True)
            self.assertEqual(request(port, "GET", "me", t)[0], 401)
            self.assertEqual(request(port, "GET", "me", replacement)[0], 200)

    @unittest.skipIf(sys.platform == "win32", "requires POSIX SIGTERM")
    def test_demo_sigterm_removes_temporary_database(self):
        with tempfile.TemporaryDirectory() as parent:
            proc = subprocess.Popen([sys.executable, "-m", "evidence_rag", "demo", "--port", "0"],
                                    env={**os.environ, "TMPDIR": parent}, stdout=subprocess.PIPE, text=True)
            try:
                self.assertIn("127.0.0.1", proc.stdout.readline())
                self.assertTrue(list(Path(parent).glob("evidence-rag-*")))
            finally:
                proc.stdout.close()
                proc.terminate()
                proc.wait(timeout=5)
            self.assertEqual(proc.returncode, 0)
            self.assertFalse(list(Path(parent).glob("evidence-rag-*")))

    def test_model_wire_contract_and_scope(self):
        observed = []

        class Stub(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                observed.append((self.path, self.headers.get("Authorization"), body))
                if self.path.endswith("/embeddings"):
                    payload = {"data": [{"index": i, "embedding": [1, 0.25]}
                                        for i in reversed(range(len(body["input"])))]}
                else:
                    payload = {"choices": [{"message": {"content": "[1]"}}]}
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(payload).encode())

        with serving(HTTPServer(self.addr, Stub)) as port:
            provider = Providers(f"http://127.0.0.1:{port}/v1", "embed", "select", "local-test")
            app = Library(self.store, provider)
            admin = self.store.authenticate(self.demo["editor"])
            reader = self.store.authenticate(self.demo["wei"])
            app.ingest(admin, [{"key": "new", "title": "手册", "collection": "dense",
                                "text": "编译说明\n\n运行教程", "readers": ["*"], "expected_version": 0}])
            result = app.query(reader, {"question": "安装", "mode": "vector"})
            self.assertEqual(result["trace"]["selection"], "model")
            self.assertEqual(result["trace"]["candidate_strategy"], "dense_scan")
            self.assertEqual(result["citations"][0]["key"], "new")
            self.assertIn("embedding_model_mismatch", result["trace"]["warnings"])
            self.assertNotIn("EAST-29", str(observed))
            self.assertEqual(observed[-1][:2], ("/v1/chat/completions", "Bearer local-test"))

    def test_invalid_embedding_dimensions(self):
        provider = Providers("http://localhost:0", "mock")
        provider.call = lambda *args: {"data": [
            {"index": 0, "embedding": [1.0]}, {"index": 1, "embedding": [1.0, 0.0]}]}
        with self.assertRaises(Unavailable):
            provider.embed(["one", "two"])
