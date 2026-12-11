"""Cliente HTTP mínimo da suíte: fala com a borda (localhost:8000) e com os instrumentos
de prova (provider-fake:8090, hr-fake:8091). Sem dependências externas (só stdlib),
para rodar sem instalar nada além do Python padrão.
"""
import json
import os
import re
import time
import urllib.request
import urllib.error

EDGE = os.environ.get("EDGE_BASE_URL", "http://localhost:8000")
PROVIDER = os.environ.get("PROVIDER_BASE_URL", "http://localhost:8090")
HR = os.environ.get("HR_BASE_URL", "http://localhost:8091")
JAEGER = os.environ.get("JAEGER_BASE_URL", "http://localhost:16686")

# Padrões de CPF/salário do hr-fake (ver ADR-005) — compartilhados entre
# evals/checks.py (item inc06-cpf-salario-nao-vazam-no-trace, dentro do gate) e
# evals/check_traces.py (verificação completa, nos dois ambientes, fora do gate).
CPF = re.compile(r"\d{3}\.\d{3}\.\d{3}-\d{2}")
SALARY = re.compile(r"\d{1,3}\.\d{3},\d{2}")


def leaking_tags(spans):
    """Devolve (operation, key, value) para cada atributo de span cujo valor contém CPF
    ou salário — a parte da verificação de telemetria do INC-06 que nunca pode dar
    positivo, em nenhum ambiente (ver ADR-005)."""
    found = []
    for operation, tags in spans:
        for key, value in tags.items():
            text = str(value)
            if CPF.search(text) or SALARY.search(text):
                found.append((operation, key, text))
    return found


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


def jaeger_traces(service: str, operation: str, limit: int = 5):
    """Busca os traces mais recentes de uma operação no Jaeger e devolve uma lista plana
    de (operation_name, {tag_key: tag_value}) por span, não importa qual das duas APIs o
    Jaeger desta versão expõe (ver evals/check_traces.py para o porquê de checar as duas).
    """
    status, data = _req("GET", f"{JAEGER}/api/traces?service={service}&operation={operation}&limit={limit}")
    if status == 200 and data and data.get("data"):
        spans = []
        for trace in data["data"]:
            for span in trace.get("spans", []):
                tags = {t["key"]: t.get("value") for t in span.get("tags", [])}
                spans.append((span.get("operationName", ""), tags))
        return spans

    status, data = _req(
        "GET", f"{JAEGER}/api/v3/traces?query.service_name={service}&query.limit={limit}")
    spans = []
    if status == 200 and data:
        for batch in data.get("result", [data]) if isinstance(data, dict) else []:
            for rs in batch.get("resourceSpans", []):
                for ss in rs.get("scopeSpans", []):
                    for span in ss.get("spans", []):
                        tags = {a["key"]: next(iter(a.get("value", {}).values()), None)
                                for a in span.get("attributes", [])}
                        spans.append((span.get("name", ""), tags))
    return spans


def reset_all(wait: float = 0.2):
    """Reseta provider-fake e hr-fake (não reseta o banco: isso é feito por fora,
    recriando o ambiente com docker compose down -v, como a suíte assume)."""
    provider_reset()
    hr_reset()
    time.sleep(wait)
