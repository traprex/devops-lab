"""Testes de integração HTTP com servidor real, SQLite temporário e portas isoladas."""
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from server import Config, create_server
from smoke import wait_until_ready


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "lab.sqlite3"
        self.start(self.db)

    def start(self, path):
        self.server = create_server(Config(path, "2.0.0-test", "test-commit"), port=0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def tearDown(self):
        self.stop()
        self.temp.cleanup()

    def request(self, path, method="GET", payload=None, content_type=None):
        body = payload
        if payload is not None and not isinstance(payload, bytes):
            body = json.dumps(payload).encode()
        headers = {"Content-Type": content_type or "application/json"} if body is not None else {}
        req = Request(self.base + path, method=method, data=body, headers=headers)
        try:
            response = urlopen(req, timeout=3)
        except HTTPError as err:
            response = err
        with response:
            raw = response.read()
            return response.status, json.loads(raw), response.headers

    def test_health_has_no_dependency(self):
        code, data, headers = self.request("/healthz")
        self.assertEqual(code, 200)
        self.assertEqual(data, {"status": "healthy"})
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")

    def test_ready_checks_database(self):
        code, data, _ = self.request("/readyz")
        self.assertEqual(code, 200)
        self.assertEqual(data["checks"]["database"], "ok")

    def test_liveness_stays_ok_when_database_unavailable(self):
        self.stop()
        self.start(Path(self.temp.name) / "missing-parent" / "missing.sqlite3")
        self.assertEqual(self.request("/healthz")[0], 200)
        code, data, _ = self.request("/readyz")
        self.assertEqual(code, 503)
        self.assertEqual(data["status"], "not_ready")
        self.assertEqual(self.request("/api/runs")[0], 503)

    def test_release_contains_safe_metadata(self):
        code, data, _ = self.request("/api/release")
        self.assertEqual(code, 200)
        self.assertEqual(data["version"], "2.0.0-test")
        self.assertEqual(data["commit"], "test-commit")
        self.assertGreaterEqual(data["uptime_seconds"], 0)

    def test_create_and_read_run(self):
        code, run, _ = self.request("/api/runs", "POST", {"workflow": "smoke", "result": "success"})
        self.assertEqual(code, 201)
        self.assertEqual(run["workflow"], "smoke")
        self.assertEqual(self.request("/api/runs")[1]["runs"][0], run)

    def test_persistence_across_restart(self):
        self.request("/api/runs", "POST", {"workflow": "teste integração", "result": "success"})
        self.stop()
        self.start(self.db)
        self.assertEqual(self.request("/api/runs")[1]["runs"][0]["workflow"], "teste integração")

    def test_limit_and_order(self):
        for name in ["primeiro", "segundo", "terceiro"]:
            self.request("/api/runs", "POST", {"workflow": name, "result": "failed"})
        code, data, _ = self.request("/api/runs?limit=2")
        self.assertEqual(code, 200)
        self.assertEqual([run["workflow"] for run in data["runs"]], ["terceiro", "segundo"])
        self.assertEqual(self.request("/api/runs?limit=101")[0], 400)

    def test_invalid_payload_is_rejected(self):
        for payload in [{"workflow": "", "result": "success"}, {"workflow": "x", "result": "maybe"}, {"workflow": "x"}, {"workflow": "x","result":"success","secret":"never"}]:
            self.assertEqual(self.request("/api/runs", "POST", payload)[0], 422)

    def test_malformed_json_and_content_type(self):
        self.assertEqual(self.request("/api/runs", "POST", b"{broken}")[0], 400)
        self.assertEqual(self.request("/api/runs", "POST", b"x", "text/plain")[0], 415)

    def test_body_size_limit(self):
        self.assertEqual(self.request("/api/runs", "POST", b"x" * 8193)[0], 413)

    def test_parameterized_queries_and_path_traversal(self):
        payload = {"workflow": "x'); DROP TABLE runs; --", "result": "failed"}
        self.assertEqual(self.request("/api/runs", "POST", payload)[0], 201)
        self.assertEqual(self.request("/api/runs")[1]["runs"][0]["workflow"], payload["workflow"])
        self.assertEqual(self.request("/../server.py")[0], 404)

    def test_static_entry_point_and_assets(self):
        for path, fragment in [("/", b"DevOps Lab"), ("/styles.css", b":root"), ("/app.js", b"pipeline")]:
            with urlopen(self.base + path, timeout=3) as response:
                self.assertEqual(response.status, 200)
                self.assertIn(fragment, response.read())
        self.assertEqual(self.request("/unknown")[0], 404)


class StartupTests(unittest.TestCase):
    def test_retry_connection_reset_then_ready(self):
        with patch("smoke.get_json", side_effect=[
            ConnectionResetError(104, "Connection reset by peer"),
            (200, {"status": "healthy"}),
            (200, {"status": "starting"}),
            (200, {"status": "healthy"}),
            (200, {"status": "ready"}),
        ]) as request:
            wait_until_ready("http://127.0.0.1:8080", retry_delay=0)
            self.assertEqual(request.call_count, 5)

    def test_startup_failure_is_bounded(self):
        with patch("smoke.get_json", side_effect=ConnectionRefusedError):
            with self.assertRaises(RuntimeError):
                wait_until_ready("http://127.0.0.1:8080", timeout=0)


if __name__ == "__main__":
    unittest.main()
