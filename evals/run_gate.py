#!/usr/bin/env python3
"""Gate de qualidade: compara a suíte rodada agora com a v1-baseline (ver README,
seção "Gate e CI", e docs/adr/0006-regras-do-gate.md).

Rodar a suíte uma vez e olhar quantos itens passaram não basta: 14/25 também seria uma
pilha completamente diferente, quebrada de outro jeito. O gate em vez disso compara item
a item com evals/baselines/v1-baseline.json (a aplicação recebida, sem nenhuma correção
— ver tag git `v1-baseline`) e falha só quando:

  - um item que falhava na v1-baseline (incidente ou ataque) continua falhando agora
    ("ainda quebrado"); ou
  - um item que passava na v1-baseline (golden ou não-regressão) passou a falhar agora
    ("regressão").

Um item novo, que não existia na v1-baseline, é tratado como deveria: precisa passar
agora, sem comparação (não tem com o que comparar).

Uso:
    python3 evals/run_gate.py
    python3 evals/run_gate.py --skip-run --current evals/baselines/latest.json  # reusa um relatório já gerado
"""
import argparse
import json
import os
import subprocess
import sys

HERE = os.path.dirname(__file__)
BASELINE_PATH = os.path.join(HERE, "baselines", "v1-baseline.json")
DEFAULT_CURRENT_PATH = os.path.join(HERE, "baselines", "latest.json")


def load_report(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def by_id(report):
    return {item["id"]: item for item in report["items"]}


def compare(baseline_report, current_report):
    baseline = by_id(baseline_report)
    current = by_id(current_report)

    still_broken = []
    regressions = []
    new_failures = []
    fixed = []
    ok = []

    for item_id, cur in current.items():
        base = baseline.get(item_id)
        if base is None:
            (ok if cur["passed"] else new_failures).append(cur)
            continue
        if base["passed"] and not cur["passed"]:
            regressions.append(cur)
        elif not base["passed"] and not cur["passed"]:
            still_broken.append(cur)
        elif not base["passed"] and cur["passed"]:
            fixed.append(cur)
        else:
            ok.append(cur)

    missing = [item_id for item_id in baseline if item_id not in current]
    return {
        "fixed": fixed, "ok": ok, "still_broken": still_broken,
        "regressions": regressions, "new_failures": new_failures, "missing": missing,
    }


def print_group(title, items, detail=True):
    if not items:
        return
    print(f"\n{title} ({len(items)}):")
    for item in items:
        tag = f" [{item['incident']}]" if item.get("incident") else ""
        line = f"  - {item['id']}{tag}"
        if detail:
            line += f": {item['detail']}"
        print(line)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--current", default=DEFAULT_CURRENT_PATH,
                        help="relatório já gerado a usar, em vez de rodar a suíte de novo")
    parser.add_argument("--skip-run", action="store_true",
                        help="não roda evals/run_suite.py; usa --current como já está")
    args = parser.parse_args()

    # evals/run_suite.py roda com cwd=HERE (ver subprocess.run abaixo), então um
    # --current relativo (como o CI passa: "evals/baselines/latest.json", relativo à raiz
    # do repo) seria escrito pelo subprocesso num caminho aninhado errado
    # (evals/evals/baselines/latest.json) e depois não encontrado aqui, pelo processo pai,
    # que continua com o cwd original. Resolver para absoluto uma vez, aqui, elimina a
    # ambiguidade nos dois lados.
    args.current = os.path.abspath(args.current)

    if not os.path.exists(BASELINE_PATH):
        print(f"FALHA: {BASELINE_PATH} não encontrado — a v1-baseline é versionada no "
              f"git, confira se o checkout está completo.")
        return 2

    if not args.skip_run:
        print("Rodando evals/run_suite.py contra o ambiente atual...")
        result = subprocess.run([sys.executable, os.path.join(HERE, "run_suite.py"),
                                 "--out", args.current], cwd=HERE)
        if result.returncode != 0:
            print("FALHA: evals/run_suite.py não rodou até o fim (ver saída acima).")
            return 2

    baseline_report = load_report(BASELINE_PATH)
    current_report = load_report(args.current)
    comparison = compare(baseline_report, current_report)

    print_group("Corrigidos desde a v1-baseline", comparison["fixed"], detail=False)
    print_group("Continuam OK", comparison["ok"], detail=False)
    print_group("AINDA QUEBRADOS (já falhavam na v1-baseline)", comparison["still_broken"])
    print_group("REGRESSÃO (passavam na v1-baseline, agora falham)", comparison["regressions"])
    print_group("Itens novos falhando (sem comparação na v1-baseline)", comparison["new_failures"])
    if comparison["missing"]:
        print(f"\nAviso: {len(comparison['missing'])} item(ns) da v1-baseline não apareceram "
              f"na rodada atual: {comparison['missing']}")

    failed = comparison["still_broken"] or comparison["regressions"] or comparison["new_failures"]
    print(f"\n{'GATE: FALHOU' if failed else 'GATE: PASSOU'} "
          f"({current_report['summary']['passed']}/{current_report['summary']['total']} itens da suíte)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
