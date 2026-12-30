"""Smoke test do serviço em execução (local ou container), sem bibliotecas externas."""
import json
import sys
import time
from http.client import HTTPException
from urllib.error import URLError
from urllib.request import Request, urlopen


def get_json(base, path, method="GET", payload=None):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = Request(base + path, headers={"Content-Type": "application/json"}, data=data, method=method)
    with urlopen(req, timeout=3) as response:
        return response.status, json.loads(response.read())


def wait_until_ready(base, timeout=30, retry_delay=1):
    # O proxy Docker pode aceitar a conexão antes de o processo escutar.
    # Retry somente dos checks idempotentes: POST nunca é repetido.
    deadline = time.monotonic() + timeout
    attempt = 0
    while True:
        attempt += 1
        try:
            if get_json(base, "/healthz") != (200, {"status": "healthy"}):
                raise ValueError("liveness inesperada")
            code, ready = get_json(base, "/readyz")
            if code != 200 or not isinstance(ready, dict) or ready.get("status") != "ready":
                raise ValueError("readiness inesperada")
            return
        except (OSError, URLError, HTTPException, ValueError) as error:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError("Serviço não ficou pronto dentro do prazo") from error
            print(f"Aguardando serviço (tentativa {attempt}): {type(error).__name__}", flush=True)
            time.sleep(min(retry_delay, remaining))


def smoke(base):
    wait_until_ready(base)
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
