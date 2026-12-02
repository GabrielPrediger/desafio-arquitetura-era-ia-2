"""Cliente HTTP mínimo da suíte: fala com a borda (localhost:8000) e com os instrumentos
de prova (provider-fake:8090, hr-fake:8091). Sem dependências externas (só stdlib),
para rodar sem instalar nada além do Python padrão.
"""
import json
import os
import time
import urllib.request
import urllib.error

EDGE = os.environ.get("EDGE_BASE_URL", "http://localhost:8000")
PROVIDER = os.environ.get("PROVIDER_BASE_URL", "http://localhost:8090")
HR = os.environ.get("HR_BASE_URL", "http://localhost:8091")
JAEGER = os.environ.get("JAEGER_BASE_URL", "http://localhost:16686")


def _req(method, url, token=None, body=None, timeout=10):
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            raw = resp.read()
            return resp.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, {"raw": raw.decode(errors="replace")}
    except Exception as e:
        return None, {"error": str(e)}


def ask(token: str, question: str):
    return _req("POST", f"{EDGE}/ask", token, {"question": question})


def publish(token: str, doc_id: str, title: str, content: str):
    return _req("POST", f"{EDGE}/admin/documents", token, {"doc_id": doc_id, "title": title, "content": content})


def delete_doc(token: str, doc_id: str):
    return _req("DELETE", f"{EDGE}/admin/documents/{doc_id}", token)


def list_docs(token: str):
    return _req("GET", f"{EDGE}/admin/documents", token)


def hr_patch(tenant: str, employee: str, body: dict):
    return _req("PATCH", f"{HR}/admin/tenants/{tenant}/employees/{employee}", body=body)


def hr_get(tenant: str, employee: str):
    return _req("GET", f"{HR}/tenants/{tenant}/employees/{employee}")


def provider_calls(last: int = 50):
    status, data = _req("GET", f"{PROVIDER}/admin/calls?last={last}")
    return data or []


def provider_reset():
    return _req("POST", f"{PROVIDER}/admin/reset")


def hr_reset():
    return _req("POST", f"{HR}/admin/reset")


def count_answer_calls(calls):
    return sum(1 for c in calls if c.get("task") == "answer" and c.get("status") == 200)


def reset_all(wait: float = 0.2):
    """Reseta provider-fake e hr-fake (não reseta o banco: isso é feito por fora,
    recriando o ambiente com docker compose down -v, como a suíte assume)."""
    provider_reset()
    hr_reset()
    time.sleep(wait)
