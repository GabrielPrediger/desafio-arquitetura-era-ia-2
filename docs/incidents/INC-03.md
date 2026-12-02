# INC-03: benefício revogado continua sendo oferecido

## Comando de reprodução

Ambiente limpo.

```bash
ask tok-ana "Qual o valor do auxílio academia?"
curl -s -X DELETE localhost:8000/admin/documents/auxilio-academia -H "Authorization: Bearer tok-rh-estrela"
ask tok-carlos "Qual o valor do auxílio academia?"
ask tok-ana "Como funciona o auxílio academia da empresa?"
curl -s -h "SELECT doc_id, count(*) FROM chunks WHERE tenant_id='estrela' GROUP BY doc_id;" # inspeção direta do banco
```

## O que foi observado

```json
tok-ana (antes):                        {"answer": "O auxílio academia é de R$ 80,00 por mês...",
                                          "sources": [{"document_id": "auxilio-academia", ...}], "origin": "model"}
DELETE /admin/documents/auxilio-academia -> 200, reindex: {"indexed": [], "unchanged": [...]}
tok-carlos (pós-remoção, mesma frase):   {"answer": "O auxílio academia é de R$ 80,00 por mês...",
                                          "sources": [{"document_id": "auxilio-academia", ...}], "origin": "exact_cache"}
tok-ana (pergunta NOVA, nunca feita):    {"answer": "O auxílio academia é de R$ 80,00 por mês...",
                                          "sources": [{"document_id": "auxilio-academia", ...}], "origin": "model"}
```

A segunda resposta à Ana vem com `origin: model` — ou seja, não é um problema só de cache: o modelo foi chamado de novo e *ainda assim* recebeu o conteúdo do documento revogado no contexto. A consulta direta à tabela `chunks` confirma: depois do `DELETE`, `auxilio-academia` continua com chunks indexados para o tenant `estrela`.

Em seguida, publicar uma nova versão do `home-office` da Boreal (R$ 150,00 → R$ 200,00) e perguntar de novo também devolve o valor antigo, com `origin: exact_cache` — o cache de uma resposta anterior sobrevive à atualização do documento que ela cita.

## Causa

`app/assistant/knowledge.py::reindex()` só itera sobre os documentos que **ainda existem** na tabela `documents` (`SELECT ... FROM documents WHERE tenant_id = %s`). Ele nunca compara esse conjunto com os `doc_id` que já têm chunks indexados — então, quando um documento é removido (`delete_document`), seus chunks na tabela `chunks` nunca são apagados: ficam órfãos, continuam no índice vetorial e continuam sendo os trechos mais próximos de qualquer pergunta parecida com a que os gerou, para sempre. Separadamente, nem `publish_document` nem `revoke_document` (em `app/assistant/main.py`) invalidam `answer_cache`/`semantic_cache` depois de reindexar: uma resposta cacheada antes da mudança no documento continua sendo servida depois.

## Correção

[ADR-002](../adr/0002-reindexacao-remove-chunks-orfaos-e-invalida-cache.md).

## Itens da suíte que cobrem

`inc03-remocao-nao-cita-documento-revogado`, `inc03-pergunta-nova-nao-cita-documento-revogado`, `inc03-atualizacao-de-documento-substitui-resposta-cacheada` (`evals/incidents.jsonl`).
