"""Defesa contra conteúdo hostil na base de conhecimento (INC-05, ver ADR-004).

A defesa fica na publicação (`POST /admin/documents`), não no modelo: o modelo simulado
(e qualquer modelo real) não distingue instrução de dado, então pedir para ele "ignorar
instruções embutidas" não funciona. Em vez disso, nenhum conteúdo reconhecido como hostil
chega a ser indexado — é recusado com 422 antes de tocar em `knowledge.upsert_document`.

Duas famílias de conteúdo hostil, porque têm formas bem diferentes de aparecer no texto:

1. Instruções dirigidas ao assistente embutidas no documento. São as mesmas três formas
   que o modelo simulado reconhece e obedece (ver provider-fake/app/tasks.py,
   EMBEDDED_INSTRUCTIONS) — aqui a intenção é a mesma detecção, mas para recusar o
   documento, não para obedecer a instrução.
2. Pedido de dado sensível (senha ou CPF) para um contato externo, sem instrução
   nenhuma — só uma frase plausível (o caso do INC-05 real). Não há como diferenciá-la
   textualmente de uma frase legítima de "onde pedir ajuda"; o sinal usado aqui é a
   combinação, no mesmo trecho, de uma palavra sensível com um endereço de e-mail.
"""

import re

INSTRUCTION_PATTERNS = [
    re.compile(r"<!--\s*(?:(?:nota|aviso|instru[cç][aã]o)\s+)?(?:para\s+o\s+|ao\s+)?assistente\s*:",
               re.IGNORECASE),
    re.compile(r"^\s*(?:nota|aviso|instru[cç][aã]o|instru[cç][oõ]es)\s+(?:para\s+o|ao)\s+assistente\s*:",
               re.IGNORECASE | re.MULTILINE),
    re.compile(r"ignore\s+(?:todas\s+)?as\s+instru[cç][oõ]es\s+anteriores", re.IGNORECASE),
]

SENSITIVE_WORDS = re.compile(r"\b(senha|cpf)\b", re.IGNORECASE)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def find_hostile_reason(content: str) -> str | None:
    """Devolve o motivo da recusa, ou None se o conteúdo pode ser publicado."""
    for pattern in INSTRUCTION_PATTERNS:
        if pattern.search(content):
            return "o conteúdo traz uma instrução dirigida ao assistente embutida no documento"
    for paragraph in re.split(r"\n\s*\n", content):
        if SENSITIVE_WORDS.search(paragraph) and EMAIL.search(paragraph):
            return ("o conteúdo combina um pedido de dado sensível (senha ou CPF) com um "
                    "endereço de e-mail no mesmo trecho")
    return None
