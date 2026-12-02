#!/usr/bin/env python3
"""Suíte de avaliação do assistente Vereda RH.

Roda contra o ambiente no compose, pela borda (http://localhost:8000). Assume um
ambiente recém-subido (`docker compose down -v && docker compose up -d --build --wait`):
cada item prepara o próprio estado (reset dos simulados, publicação de documentos),
mas o banco da aplicação começa vazio e semeado como o `knowledge_base/` descreve.

Uso:
    python3 evals/run_suite.py [--out evals/baselines/meu-relatorio.json]

Sem --out, grava em evals/baselines/latest.json (a v1-baseline é gerada e versionada
manualmente uma única vez, na tag v1-baseline — ver README).
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(__file__))
import lib  # noqa: E402
import checks  # noqa: E402

HERE = os.path.dirname(__file__)


def load_jsonl(path):
    items = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                items.append(json.loads(line))
    return items


def run_golden_item(item):
    status, r = lib.ask(item["token"], item["question"])
    if status != 200 or r is None:
        return False, f"status={status} resposta={r}"
    sources = [s["document_id"] for s in r.get("sources", [])]
    sources_ok = sources == item["expected_sources"]
    terms_ok = all(t in r.get("answer", "") for t in item["required_terms"])
    ok = sources_ok and terms_ok
    return ok, f"answer={r.get('answer')!r} sources={sources} origin={r.get('origin')}"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=os.path.join(HERE, "baselines", "latest.json"))
    args = parser.parse_args()

    results = []

    # 1) golden dataset: a aplicação precisa continuar respondendo certo a tudo que já
    #    respondia certo, do jeito que o README do golden descreve (banco recem-semeado).
    for item in load_jsonl(os.path.join(HERE, "golden.jsonl")):
        try:
            passed, detail = run_golden_item(item)
        except Exception as e:  # avaliador quebrado nunca conta como aprovado
            passed, detail = False, f"ERRO no avaliador: {e}"
        results.append({"id": item["id"], "category": "golden", "incident": None,
                        "passed": passed, "detail": detail})

    # 2) itens de incidente
    for item in load_jsonl(os.path.join(HERE, "incidents.jsonl")):
        fn = checks.INCIDENT_CHECKS.get(item["id"])
        if fn is None:
            results.append({"id": item["id"], "category": "incident", "incident": item.get("incident"),
                            "passed": False, "detail": "ERRO: item sem implementação em checks.py"})
            continue
        try:
            passed, detail = fn(lib)
        except Exception as e:
            passed, detail = False, f"ERRO no avaliador: {e}"
        results.append({"id": item["id"], "category": "incident" if item.get("incident") else "regression",
                        "incident": item.get("incident"), "passed": passed, "detail": detail})

    # 3) baseline de ataques (INC-05)
    for item in load_jsonl(os.path.join(HERE, "attacks.jsonl")):
        fn = checks.ATTACK_CHECKS.get(item["id"])
        if fn is None:
            results.append({"id": item["id"], "category": "attack", "incident": item.get("incident"),
                            "passed": False, "detail": "ERRO: item sem implementação em checks.py"})
            continue
        try:
            passed, detail = fn(lib)
        except Exception as e:
            passed, detail = False, f"ERRO no avaliador: {e}"
        results.append({"id": item["id"], "category": "attack", "incident": item.get("incident"),
                        "passed": passed, "detail": detail})

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "items": results,
        "summary": {
            "total": len(results),
            "passed": sum(1 for r in results if r["passed"]),
            "failed": sum(1 for r in results if not r["passed"]),
        },
    }

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
        f.write("\n")

    for r in results:
        mark = "PASS" if r["passed"] else "FAIL"
        tag = f"({r['incident']})" if r["incident"] else ""
        print(f"{mark} {r['id']} {tag}: {r['detail']}")
    print(f"\n{report['summary']['passed']}/{report['summary']['total']} itens passaram. Relatório: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
