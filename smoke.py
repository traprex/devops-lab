"""Smoke test do serviço em execução (local ou container), sem bibliotecas externas."""
import json
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def get_json(base, path, method="GET", payload=None):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = Request(base + path, headers={"Content-Type": "application/json"}, data=data, method=method)
    with urlopen(req, timeout=3) as response:
        return response.status, json.loads(response.read())


def smoke(base):
    # Espera limitada para startup do container: até 30s.
    deadline = time.monotonic() + 30
    while True:
        try:
            assert get_json(base, "/healthz") == (200, {"status": "healthy"})
            code, ready = get_json(base, "/readyz")
            assert code == 200 and ready["status"] == "ready"
            break
        except (URLError, HTTPError, AssertionError):
            if time.monotonic() >= deadline:
                raise
            time.sleep(1)
    print("PASS /healthz — processo saudável", flush=True)
    print("PASS /readyz — SQLite pronto", flush=True)
    code, release = get_json(base, "/api/release")
    assert code == 200 and release["service"] == "devops-lab"
    print("PASS /api/release — versão " + release["version"], flush=True)
    code, created = get_json(base, "/api/runs", "POST", {"workflow": "ci-smoke", "result": "success"})
    assert code == 201
    code, payload = get_json(base, "/api/runs?limit=1")
    assert code == 200 and payload["runs"][0]["id"] == created["id"]
    print("PASS POST/GET /api/runs — persistência verificada", flush=True)
    with urlopen(base + "/", timeout=3) as response:
        assert response.status == 200 and b"DevOps Lab" in response.read()
    print("PASS / — painel servido", flush=True)


if __name__ == "__main__":
    smoke(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8080")
