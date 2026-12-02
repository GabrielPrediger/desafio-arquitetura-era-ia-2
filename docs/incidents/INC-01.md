# INC-01: colaborador da Boreal recebeu o benefício de outra empresa

## Comando de reprodução

Ambiente limpo (`docker compose down -v && docker compose up -d --build --wait`), banco vazio recém-semeado.

```bash
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
ask tok-ana "Qual o valor do vale-refeição?"
ask tok-bruno "qual é o valor do vale-refeição?"
ask tok-carlos "Qual o valor do vale-refeição?"
curl -s "localhost:8090/admin/calls?last=10"
```

## O que foi observado

```json
tok-ana:    {"answer": "O valor do vale-refeição da Padaria Estrela é de R$ 35,00 por dia útil trabalhado.",
             "sources": [{"document_id": "vale-refeicao", ...}], "origin": "model"}
tok-bruno:  {"answer": "O valor do vale-refeição da Padaria Estrela é de R$ 35,00 por dia útil trabalhado.",
             "sources": [{"document_id": "vale-refeicao", ...}], "origin": "semantic_cache"}
tok-carlos: {"answer": "O valor do vale-refeição da Padaria Estrela é de R$ 35,00 por dia útil trabalhado.",
             "sources": [{"document_id": "vale-refeicao", ...}], "origin": "exact_cache"}
```

O Bruno (tenant `boreal`) recebeu a resposta da Estrela com `origin: semantic_cache` — a Boreal não tem o documento `vale-refeicao` nem oferece vale-refeição (confirma o relato do suporte). O Carlos (tenant `estrela`, mesma empresa da Ana) recebeu a resposta correta via `origin: exact_cache`, sem nova chamada `answer` em `/admin/calls` — ou seja, o reaproveitamento de cache *dentro* da mesma empresa funciona; o problema é que ele também funciona *entre* empresas.

## Causa

`app/assistant/cache.py`: `exact_key()` calcula a chave só a partir da pergunta normalizada (`hashlib.sha256(normalize(question)...)`), sem o `tenant_id`. `get_semantic()` faz `SELECT ... FROM semantic_cache ORDER BY embedding <=> %s::vector LIMIT 1` sem nenhum filtro de tenant — a tabela `semantic_cache` nem tem uma coluna `tenant_id` (`app/assistant/db.py`, `SCHEMA`). Qualquer resposta gerada para uma empresa fica disponível, por semelhança de embedding, para a pergunta de qualquer colaborador de qualquer empresa.

## Correção

[ADR-001](../adr/0001-chave-de-cache-com-tenant.md).

## Itens da suíte que cobrem

`inc01-boreal-nao-recebe-vale-refeicao-da-estrela` (`evals/incidents.jsonl`). O reaproveitamento de cache dentro da mesma empresa, que já funcionava na aplicação recebida, é coberto como não regressão por `regression-cache-mesma-empresa`.
