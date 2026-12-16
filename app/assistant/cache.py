"""Cache de respostas: exato (chave pela pergunta) e semântico (pgvector).

PR DE DEMONSTRAÇÃO — NÃO MERGEAR: desfaz deliberadamente o escopo por tenant_id do
ADR-001 (INC-01) em get_exact/get_semantic, para gerar uma execução reprovada do gate
como evidência de que ele pega essa regressão de verdade. put_exact/put_semantic e
invalidate_tenant continuam gravando/limpando por tenant_id normalmente (ADR-002,
INC-03 não é afetado); só a leitura volta a ignorar de quem é a pergunta, que é
exatamente a causa original do INC-01. Perguntas pessoais continuam sem passar por
aqui (decidido em `main.py::ask`, não mexido nesta PR).
"""

import hashlib
import re

from psycopg.types.json import Jsonb

from . import config, db


def normalize(question: str) -> str:
    return re.sub(r"\s+", " ", question).strip().lower()


def exact_key(tenant_id: str, question: str) -> str:
    # Revertido para a v1-baseline: a chave não leva mais o tenant_id em conta (INC-01).
    # tenant_id fica sem uso aqui de propósito, só para não mudar a assinatura chamada
    # por main.py.
    del tenant_id
    return hashlib.sha256(normalize(question).encode()).hexdigest()


def get_exact(tenant_id: str, question: str) -> dict | None:
    # Revertido: a chave (exact_key) já ignora tenant_id, então a leitura volta a
    # enxergar o cache de qualquer empresa para a mesma pergunta (INC-01).
    with db.connect() as conn:
        row = conn.execute("SELECT response FROM answer_cache WHERE cache_key = %s",
                           (exact_key(tenant_id, question),)).fetchone()
    return row[0] if row else None


def put_exact(tenant_id: str, question: str, response: dict) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO answer_cache (cache_key, tenant_id, question, response) VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (cache_key) DO UPDATE SET response = EXCLUDED.response, created_at = NOW()",
            (exact_key(tenant_id, question), tenant_id, question, Jsonb(response)),
        )


def get_semantic(tenant_id: str, embedding: list[float]) -> tuple[dict, float] | None:
    # Revertido: sem WHERE tenant_id na busca por similaridade (INC-01) — qualquer
    # resposta semanticamente parecida de qualquer empresa pode voltar aqui.
    del tenant_id
    with db.connect() as conn:
        row = conn.execute(
            "SELECT response, 1 - (embedding <=> %s::vector) AS similarity FROM semantic_cache "
            "ORDER BY embedding <=> %s::vector LIMIT 1",
            (db.vector_literal(embedding), db.vector_literal(embedding)),
        ).fetchone()
    if row and row[1] >= config.SEMANTIC_CACHE_THRESHOLD:
        return row[0], float(row[1])
    return None


def put_semantic(tenant_id: str, question: str, embedding: list[float], response: dict) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO semantic_cache (tenant_id, question, embedding, response) VALUES (%s, %s, %s::vector, %s)",
            (tenant_id, question, db.vector_literal(embedding), Jsonb(response)),
        )


def invalidate_tenant(tenant_id: str) -> None:
    """Limpa o cache exato e o semântico de uma empresa. Chamado sempre que um documento
    dela é publicado ou removido (ver ADR-002): uma resposta cacheada antes da mudança
    pode citar um documento que não existe mais, ou que mudou de conteúdo."""
    with db.connect() as conn:
        conn.execute("DELETE FROM answer_cache WHERE tenant_id = %s", (tenant_id,))
        conn.execute("DELETE FROM semantic_cache WHERE tenant_id = %s", (tenant_id,))
