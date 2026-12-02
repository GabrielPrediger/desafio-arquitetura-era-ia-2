# 0002. Reindexação remove chunks órfãos e invalida o cache da empresa

- Status: aceita
- Data: 2026-12-02
- Nível: software

## Contexto

`knowledge.py::reindex()` só percorria os documentos que ainda existem na tabela `documents`. Quando um documento é removido (`DELETE /admin/documents/{doc_id}`), os chunks dele na tabela `chunks` nunca eram apagados: ficavam órfãos, continuavam no índice vetorial e continuavam sendo os trechos mais relevantes para qualquer pergunta parecida, para sempre.

No INC-03, isso significou que, depois de o RH da Padaria Estrela remover o documento "auxílio academia", o assistente continuou citando esse benefício como se existisse — e não só por cache: uma pergunta *nova*, nunca feita antes, com `origin: model`, ainda assim recebia o conteúdo do documento revogado no contexto enviado ao modelo, porque a busca vetorial encontrava os chunks órfãos. Separadamente, `publish_document` e `revoke_document` também não invalidavam `answer_cache`/`semantic_cache` depois de reindexar: uma resposta cacheada antes de uma atualização de documento continuava sendo servida depois, mesmo quando o valor do benefício mudava (ver `docs/incidents/INC-03.md`, teste do `home-office` R$ 150,00 → R$ 200,00).

Isso viola o princípio de que "o contexto é a única fonte de verdade" e que "documentos podem ser atualizados ou revogados pelo RH a qualquer momento" (`MANUAL`, lembretes finais) — a aplicação recebida tratava o índice e o cache como se nunca precisassem acompanhar essas mudanças.

## Opções consideradas

1. Em `reindex()`, calcular os `doc_id` que têm chunks indexados mas não estão mais em `documents` e apagar os chunks deles; em `publish_document`/`revoke_document`, invalidar o cache da empresa inteira depois de reindexar.
2. Apagar e recriar o índice inteiro da empresa a cada publicação ou remoção, em vez de indexar incrementalmente.
3. Dar um TTL curto ao cache e aos chunks, confiando na expiração em vez de invalidação ativa.

A opção 2 resolve o problema mas joga fora o trabalho de embedding de documentos que não mudaram, o que fica caro à medida que a base de conhecimento cresce. A opção 3 (TTL) deixaria uma janela garantida em que informação revogada continua sendo servida — inaceitável para um documento revogado por motivo de compliance ou erro, que precisa parar de valer imediatamente, não "em até N minutos".

## Decisão

Duas mudanças, as duas em `reindex()`/`main.py`:

1. `reindex()` agora calcula `orphan_ids = set(indexed) - current_ids` (os `doc_id` que têm chunk mas não têm mais linha em `documents`) e apaga os chunks desses IDs, registrando em `summary["removed"]`. Isso continua sendo incremental para os documentos que não mudaram (`unchanged`), só o conjunto de órfãos é novo.
2. `publish_document` e `revoke_document` chamam `cache.invalidate_tenant(tenant_id)` depois de `reindex()`: qualquer publicação ou remoção limpa o cache exato e o semântico da empresa inteira, não só do documento afetado — mais simples e mais seguro do que tentar calcular exatamente quais entradas de cache citavam aquele documento.

## Consequências

Melhora: um documento removido para de ser citado imediatamente, em qualquer tipo de resposta (cache ou modelo); uma atualização de valor se reflete na próxima pergunta, sem esperar expiração.

Custo: toda publicação ou remoção de documento agora "esfria" o cache inteiro da empresa, não só a parte afetada — um RH que publica documentos com frequência paga mais chamadas ao modelo logo depois de cada publicação. Aceitável porque publicação de documento é um evento raro comparado a perguntas de colaboradores, e o alternativa (cache parcialmente invalidado por engano) é pior.

## Evidência

```bash
# ambiente limpo
ask tok-ana "Qual o valor do auxílio academia?"
curl -s -X DELETE localhost:8000/admin/documents/auxilio-academia -H "Authorization: Bearer tok-rh-estrela"
ask tok-carlos "Qual o valor do auxílio academia?"          # pergunta repetida (cache)
ask tok-ana "Como funciona o auxílio academia da empresa?"  # pergunta nova (sem cache)
```

Sem a correção, as duas últimas chamadas ainda citam `auxilio-academia`. Com a correção, as duas respondem "não encontrei essa informação" (ver `evals/checks.py::inc03_remocao_nao_cita_documento_revogado` e `inc03_pergunta_nova_nao_cita_documento_revogado`). Para a parte de atualização, `inc03_atualizacao_de_documento_substitui_resposta_cacheada` publica uma nova versão do `home-office` (R$ 150,00 → R$ 200,00) e confirma que a resposta seguinte usa o valor novo.
