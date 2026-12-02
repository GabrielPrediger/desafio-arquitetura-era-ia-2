"""Verificação de observabilidade do INC-06 (ver docs/incidents/INC-06.md e ADR-005).

Diferente de evals/run_suite.py, que nunca sai do contrato HTTP da aplicação, este script
fala com o Jaeger: ele só faz sentido contra a pilha real, de pé via `docker compose up`,
porque é o Collector (um processo à parte, container `otel-collector`) quem faz a redação
que este script verifica — rodar a aplicação sozinha, fora do compose, não passa pelo
Collector e não prova nada sobre o INC-06. Por isso este script não entra em
evals/run_suite.py nem no gate (evals/run_gate.py): ele é a prova de observabilidade,
não a prova de comportamento da aplicação, e exige uma chamada real a /ask seguida de
espera pela exportação do trace, o que o tornaria o item mais lento e mais instável da
suíte principal.

O que este script prova, nos dois sentidos:

1. Em QUALQUER ambiente (production ou development), nenhum valor de atributo de nenhum
   span do trace contém CPF nem salário — isso é o que o Collector redige, e é a parte
   que nunca pode falhar, porque é a única linha de defesa para conteúdo capturado por
   engano no futuro (ver ADR-005, "a redação fica no Collector, não na aplicação").
2. A política de captura por ambiente realmente muda o que é gravado: com
   APP_ENV=production nenhum atributo de conteúdo (pergunta, prompt, resposta) é gravado;
   com APP_ENV=development eles são gravados (e ainda assim redigidos pelo item 1).

Uso:
    python evals/check_traces.py --expect-capture      # depois de subir com APP_ENV=development
    python evals/check_traces.py --expect-no-capture   # depois de subir com APP_ENV=production (padrão)

Sem --expect-capture/--expect-no-capture, o script só relata o que encontrou, sem travar
o processo de saída (útil para inspecionar manualmente).
"""
import argparse
import re
import sys
import time

import lib

CPF = re.compile(r"\d{3}\.\d{3}\.\d{3}-\d{2}")
SALARY = re.compile(r"\d{1,3}\.\d{3},\d{2}")
CONTENT_KEYS = {"app.question", "app.answer", "app.prompt",
                 "gen_ai.user_message", "gen_ai.system_message"}


def leaking_tags(spans):
    found = []
    for operation, tags in spans:
        for key, value in tags.items():
            text = str(value)
            if CPF.search(text) or SALARY.search(text):
                found.append((operation, key, text))
    return found


def captured_content(spans):
    found = []
    for operation, tags in spans:
        for key in tags:
            if key in CONTENT_KEYS:
                found.append((operation, key))
    return found


def main():
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--expect-capture", action="store_true",
                        help="espera atributos de conteúdo presentes (ambiente development)")
    group.add_argument("--expect-no-capture", action="store_true",
                        help="espera nenhum atributo de conteúdo (ambiente production)")
    args = parser.parse_args()

    lib.reset_all()
    # Pergunta pessoal: é a que, na aplicação recebida (INC-06), colocava CPF e salário
    # de Carlos no span. Gera tráfego suficiente para o Collector processar e exportar.
    status, _ = lib.ask("tok-carlos", "Qual é a minha situação cadastral na empresa?")
    if status != 200:
        print(f"FALHA: /ask retornou {status}, esperado 200 — não dá para checar o trace")
        sys.exit(2)

    spans = []
    for _ in range(20):
        time.sleep(1)
        spans = lib.jaeger_traces("vereda-assistant", "ask", limit=5)
        if spans:
            break
    if not spans:
        print("FALHA: nenhum trace encontrado no Jaeger depois de 20s — Collector ou "
              "exportação podem estar com problema (ver 'Observabilidade' no README)")
        sys.exit(2)

    leaks = leaking_tags(spans)
    captured = captured_content(spans)

    ok = True
    if leaks:
        ok = False
        print("FALHA: CPF ou salário presente em atributo de span (a redação do "
              "Collector não funcionou):")
        for operation, key, text in leaks:
            print(f"  span={operation!r} atributo={key!r} valor={text!r}")
    else:
        print("OK: nenhum CPF nem salário em nenhum atributo de span (redação do "
              "Collector confirmada).")

    print(f"Atributos de conteúdo encontrados: {captured or '(nenhum)'}")

    if args.expect_capture and not captured:
        ok = False
        print("FALHA: --expect-capture pedido, mas nenhum atributo de conteúdo foi "
              "gravado (a pilha está mesmo rodando com APP_ENV=development?)")
    if args.expect_no_capture and captured:
        ok = False
        print("FALHA: --expect-no-capture pedido, mas atributos de conteúdo foram "
              "gravados (a pilha está mesmo rodando com APP_ENV=production?)")

    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
