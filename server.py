"""DevOps Lab: serviço HTTP educacional com checks independentes de saúde e prontidão."""
from __future__ import annotations

import json
import logging
import os
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

LOGGER = logging.getLogger("devops_lab")
BASE_DIR = Path(__file__).resolve().parent
MAX_JSON_BYTES = 8 * 1024
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
}
ALLOWED_RESULTS = {"success", "failed", "cancelled"}


@dataclass(frozen=True)
class Config:
    db_path: Path
    version: str = "1.0.0"
    commit: str = "local"

    @classmethod
    def from_env(cls) -> Config:
        return cls(
            db_path=Path(os.environ.get("DB_PATH", "lab.sqlite3")),
            version=os.environ.get("APP_VERSION", "1.0.0")[:64],
            commit=os.environ.get("APP_COMMIT", "local")[:64],
        )


class RunStore:
    def __init__(self, path: Path):
        self.path = path.resolve()

    def _connect(self, mode: str) -> sqlite3.Connection:
        uri = "file:" + quote(str(self.path), safe="/:") + "?mode=" + mode
        connection = sqlite3.connect(uri, uri=True, timeout=2)
        connection.row_factory = sqlite3.Row
        return connection

    def initialize(self) -> bool:
        try:
            with self._connect("rwc") as conn:
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS runs (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        workflow TEXT NOT NULL,
                        result TEXT NOT NULL CHECK (result IN ('success','failed','cancelled')),
                        created_at TEXT NOT NULL
                    )
                """)
            conn.close()
            return True
        except sqlite3.Error:
            # Não registre path, SQL ou dados de entrada no log público.
            LOGGER.warning("Database unavailable during startup; readiness may be false.")
            return False

    def ready(self) -> bool:
        try:
            conn = self._connect("ro")
            try:
                conn.execute("SELECT id FROM runs LIMIT 1").fetchone()
                return True
            finally:
                conn.close()
        except sqlite3.Error:
            return False

    def list(self, limit: int) -> list[dict]:
        conn = self._connect("ro")
        try:
            return [dict(row) for row in conn.execute(
                "SELECT id, workflow, result, created_at FROM runs ORDER BY id DESC LIMIT ?",
                (limit,),
            )]
        finally:
            conn.close()

    def create(self, workflow: str, result: str) -> dict:
        conn = self._connect("rw")
        try:
            created_at = datetime.now(timezone.utc).isoformat()
            with conn:
                cursor = conn.execute(
                    "INSERT INTO runs (workflow, result, created_at) VALUES (?, ?, ?)",
                    (workflow, result, created_at),
                )
                identifier = cursor.lastrowid
            return {"id": identifier, "workflow": workflow, "result": result, "created_at": created_at}
        finally:
            conn.close()


def create_server(config: Config, host: str = "127.0.0.1", port: int = 8080) -> ThreadingHTTPServer:
    """Inicializa o banco e mantém o processo ativo mesmo se a dependência falhar."""
    store = RunStore(config.db_path)
    store.initialize()
    started = time.monotonic()

    class Handler(BaseHTTPRequestHandler):
        server_version = "DevOpsLab"
        sys_version = ""

        def setup(self):
            super().setup()
            self.connection.settimeout(5)

        def log_message(self, _format, *args):
            # Evita registrar parâmetros de URL, corpo ou cabeçalhos.
            return

        def _respond(self, status: int, raw: bytes, content_type: str):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(raw)

        def _json(self, status: int, payload: dict | list):
            raw = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
            self._respond(status, raw, "application/json; charset=utf-8")

        def _error(self, status: int, code: str):
            self._json(status, {"error": code})

        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            target = urlsplit(self.path)
            route = target.path
            if route in STATIC:
                filename, mime = STATIC[route]
                try:
                    self._respond(HTTPStatus.OK, (BASE_DIR / filename).read_bytes(), mime)
                except OSError:
                    self._error(HTTPStatus.NOT_FOUND, "asset_not_found")
                return
            if route == "/healthz":
                # Liveness não depende do SQLite: o processo continua vivo se o DB falhar.
                self._json(HTTPStatus.OK, {"status": "healthy"})
                return
            if route == "/readyz":
                ready = store.ready()
                self._json(HTTPStatus.OK if ready else HTTPStatus.SERVICE_UNAVAILABLE, {
                    "status": "ready" if ready else "not_ready",
                    "checks": {"database": "ok" if ready else "unavailable"},
                })
                return
            if route == "/api/release":
                self._json(HTTPStatus.OK, {
                    "service": "devops-lab",
                    "version": config.version,
                    "commit": config.commit,
                    "uptime_seconds": round(time.monotonic() - started, 2),
                })
                return
            if route == "/api/runs":
                params = parse_qs(target.query, keep_blank_values=True)
                try:
                    limit = int(params.get("limit", ["20"])[0])
                    if not 1 <= limit <= 100:
                        raise ValueError
                except ValueError:
                    self._error(HTTPStatus.BAD_REQUEST, "invalid_limit")
                    return
                try:
                    self._json(HTTPStatus.OK, {"runs": store.list(limit)})
                except sqlite3.Error:
                    self._error(HTTPStatus.SERVICE_UNAVAILABLE, "database_unavailable")
                return
            self._error(HTTPStatus.NOT_FOUND, "not_found")

        def do_POST(self):
            if urlsplit(self.path).path != "/api/runs":
                self._error(HTTPStatus.NOT_FOUND, "not_found")
                return
            if self.headers.get("Transfer-Encoding"):
                self._error(HTTPStatus.BAD_REQUEST, "unsupported_transfer_encoding")
                return
            if self.headers.get_content_type() != "application/json":
                self._error(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "expected_application_json")
                return
            try:
                length = int(self.headers.get("Content-Length", ""))
            except ValueError:
                self._error(HTTPStatus.LENGTH_REQUIRED, "length_required")
                return
            if not 0 < length <= MAX_JSON_BYTES:
                self._error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "invalid_body_size")
                return
            try:
                data = json.loads(self.rfile.read(length).decode("utf-8"))
            except (UnicodeError, ValueError):
                self._error(HTTPStatus.BAD_REQUEST, "invalid_json")
                return
            if not isinstance(data, dict) or set(data) != {"workflow", "result"}:
                self._error(HTTPStatus.UNPROCESSABLE_ENTITY, "invalid_payload")
                return
            workflow, result = data["workflow"], data["result"]
            if (not isinstance(workflow, str) or not workflow.strip()
                or len(workflow.strip()) > 80 or not isinstance(result, str)
                or result not in ALLOWED_RESULTS):
                self._error(HTTPStatus.UNPROCESSABLE_ENTITY, "invalid_workflow_or_result")
                return
            try:
                created = store.create(workflow.strip(), result)
                self._json(HTTPStatus.CREATED, created)
            except sqlite3.Error:
                self._error(HTTPStatus.SERVICE_UNAVAILABLE, "database_unavailable")

    return ThreadingHTTPServer((host, port), Handler)


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8080"))
    server = create_server(Config.from_env(), host, port)
    LOGGER.info("DevOps Lab listening on %s:%s", host, port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
