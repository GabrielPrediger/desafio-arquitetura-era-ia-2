# INC-04: o custo com IA mais que triplicou, sem nenhum erro

## Comando de reprodução

```bash
curl -s -X POST localhost:8090/admin/reset
ask tok-daniela "Qual a operadora do plano de saúde?"
ask tok-daniela "As férias coletivas são descontadas do saldo?"
curl -s "localhost:8090/admin/calls?last=10"
```

## O que foi observado

```json
chamada 1 (answer): {"input_tokens": 1643, "cached_tokens": 0}
chamada 2 (answer): {"input_tokens": 1645, "cached_tokens": 0}
```

Duas perguntas seguidas, chamando o modelo pela aplicação recebida: a segunda chamada tem `cached_tokens: 0`. Nenhum tokens do prefixo comum (o system prompt, praticamente idêntico nas duas chamadas) foi reaproveitado — toda chamada é cobrada como se fosse a primeira. Isso bate com `app/CHANGELOG.md` (12/08/2026: "o assistente passa a receber a data e a hora atuais no início das instruções do modelo") e com a tabela do relato: o salto de custo começa exatamente a partir de 12/08.

## Causa

`app/assistant/prompt.py::system_prompt()` monta `f"Data e hora atual: {now}\n\n{MANUAL}"` — a timestamp (com segundos/microssegundos, único por chamada) é a **primeira coisa** no conteúdo da primeira mensagem (`system`). O cache de prompt do provider-fake é por maior prefixo comum entre a entrada serializada de chamadas recentes (`provider-fake/app/main.py::cached_tokens_for`, via `common_prefix_len`); como o prefixo é comparado caractere a caractere desde o início, um timestamp diferente já no primeiro trecho do texto zera o aproveitamento de **toda** a mensagem `system` que vem depois dele — mesmo sendo, fora a timestamp, idêntica em every chamada. O texto fixo `MANUAL` sozinho tem 5.759 caracteres (≈1.440 tokens, medido diretamente no arquivo), bem acima do mínimo de 1.024 tokens exigido para o desconto — mas nunca chega a contar, porque o prefixo nunca sobrevive ao primeiro caractere.

## Correção

[ADR-003](../adr/0003-prompt-estavel-com-timestamp-no-fim.md).

## Itens da suíte que cobrem

`inc04-segunda-chamada-reaproveita-prefixo` (`evals/incidents.jsonl`).
