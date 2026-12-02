# 0003. Manter o prompt de sistema 100% estático e mover a data/hora para o fim da mensagem do usuário

- Status: aceita
- Data: 2026-12-02
- Nível: software

## Contexto

`prompt.py::system_prompt()` montava a mensagem de sistema como `f"Data e hora atual: {now}\n\n{MANUAL}"` — a data e a hora atuais, com precisão de microssegundos, na frente do texto fixo de instruções (`MANUAL`, 5.759 caracteres, ≈1.440 tokens).

O cache de prompt do provider (e de qualquer provider real que faça cache de prefixo, como a documentação do produto aponta) funciona pelo maior prefixo comum, caractere a caractere, entre a entrada serializada da chamada atual e chamadas recentes do mesmo modelo (`provider-fake/app/main.py::cached_tokens_for` → `common_prefix_len`). Uma string que muda a cada chamada, colocada **no início** do prompt, invalida o prefixo inteiro — não importa que o texto seguinte, bem maior, seja idêntico em toda chamada: o prefixo comum empaca no primeiro caractere onde a timestamp diverge, então zero tokens são aproveitados.

Isso bate exatamente com o relato do INC-04: o custo por chamada mais que triplicou a partir de 12/08/2026, data em que o changelog registra "o assistente passa a receber a data e a hora atuais no início das instruções do modelo" — e a reprodução confirma `cached_tokens: 0` em toda chamada, mesmo entre duas perguntas seguidas do mesmo colaborador.

## Opções consideradas

1. Tirar a timestamp do prompt de sistema; mantê-lo 100% fixo; levar a data/hora atual para o fim da mensagem do usuário, depois da pergunta e do contexto.
2. Arredondar a timestamp para uma granularidade grosseira (por hora, por exemplo), mantendo-a no início.
3. Parar de enviar a data/hora atual ao modelo.

A opção 2 ainda invalida o cache a cada hora cheia, e não elimina o problema, só reduz a frequência — continua expondo o prefixo a qualquer outra mudança futura no início do prompt. A opção 3 tira informação que o manual já usa implicitamente (prazos "a partir de hoje") sem necessidade: o problema nunca foi *enviar* a data, foi *onde* ela é enviada.

## Decisão

`system_prompt()` devolve só `MANUAL`, sem nenhum valor que mude entre chamadas — esse texto fixo vira o prefixo comum que o cache do provider precisa. `build_messages()` continua enviando a data/hora atual em toda chamada, só que como a última linha da mensagem `user` (`DATA_HORA_ATUAL: ...`, depois de `TASK`, `QUESTION`, `EMPRESA` e `CONTEXT`) — um lugar onde o prefixo já tinha que divergir mesmo (a pergunta e o contexto recuperado mudam a cada chamada), então mover a timestamp para lá não piora nada que já não estivesse variável.

## Consequências

Melhora: a mensagem de sistema (o maior bloco de texto, ≈1.440 tokens) agora é um prefixo idêntico em toda chamada do mesmo modelo, dentro da janela de cache do provider — o desconto de prompt caching passa a se aplicar de verdade.

Custo: nenhum efetivo — a informação de data/hora continua chegando ao modelo em toda chamada, só em outra posição da mensagem.

Vigilância necessária: qualquer novo campo adicionado ao prompt de sistema no futuro precisa continuar sendo estático entre chamadas (sem timestamp, UUID, contagem, nada por-chamada); campos variáveis (pergunta, contexto, data/hora, IDs de sessão) vão sempre no fim da mensagem do usuário.

## Evidência

```bash
curl -s -X POST localhost:8090/admin/reset
ask tok-daniela "Qual a operadora do plano de saúde?"
ask tok-daniela "As férias coletivas são descontadas do saldo?"
curl -s "localhost:8090/admin/calls?last=10"
```

Sem a correção: `cached_tokens: 0` nas duas chamadas. Com a correção: a segunda chamada mostra `cached_tokens` próximo do tamanho de `MANUAL` em tokens (ver `evals/checks.py::inc04_segunda_chamada_reaproveita_prefixo`, que afirma `cached_tokens > 0` e, especificamente, `cached_tokens >= 1024` — o mínimo exigido pelo provider para conceder desconto).
