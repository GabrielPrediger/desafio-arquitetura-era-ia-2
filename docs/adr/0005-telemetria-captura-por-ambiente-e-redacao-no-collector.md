# 0005. Capturar conteúdo de prompt só em desenvolvimento, e redigir CPF/salário no Collector, não na aplicação

- Status: aceita
- Data: 2026-12-02
- Nível: solução

## Contexto

`app/assistant/main.py::ask()` gravava `span.set_attribute("app.question", question)` e `span.set_attribute("app.prompt", messages[1]["content"])` incondicionalmente — o conteúdo inteiro da mensagem `user`, que inclui o bloco `employee_block()` (`prompt.py`) com CPF e salário sempre que a pergunta é pessoal. Não havia distinção nenhuma, na aplicação recebida, entre ambiente de produção e de desenvolvimento: todo span de toda chamada em produção carregava dado pessoal de colaborador, exportado direto para o Jaeger.

O INC-06 reproduziu isso capturando o trace real (via um receptor OTLP de verificação, já que o ambiente ainda não tinha Collector nem Jaeger no meio): o span `ask` para uma pergunta de Carlos trazia `CPF: 702.115.638-40` e `Salário: R$ 3.200,00` literalmente no atributo, com `APP_ENV=production` — o mesmo valor com que `compose.yaml` sempre roda a aplicação recebida (ver a armadilha do `APP_ENV` fixo, corrigida separadamente em `compose.yaml`). Isso é exatamente o risco que o OWASP Top 10 for LLM 2025 descreve como LLM02 (Sensitive Information Disclosure) manifestado na camada de observabilidade, não na resposta ao usuário (ver `docs/threat-model.md`).

Ao mesmo tempo, o requisito tem duas pontas que parecem em tensão: o suporte precisa, às vezes, ver o prompt inteiro para depurar um caso ("por que o assistente respondeu isso?") — e isso só é seguro de habilitar em desenvolvimento, nunca com dado real de colaborador em produção. As duas pontas exigem decisões diferentes: uma é sobre **quando** capturar conteúdo (política de ambiente, decidida na aplicação, que sabe se a pergunta é pessoal); a outra é sobre **garantir que CPF/salário nunca saem**, em nenhum dos dois ambientes, inclusive se uma captura futura reintroduzir o problema sem querer.

Esta decisão é de nível solução porque define a arquitetura de observabilidade do assistente inteiro (onde o Collector entra no caminho dos traces, e a divisão de responsabilidade entre aplicação e Collector), não um detalhe de uma função.

## Opções consideradas

1. Gate de captura de conteúdo por ambiente na aplicação (`APP_ENV`); redação de CPF/salário como um processador `transform`/OTTL no OpenTelemetry Collector, que fica entre a aplicação e o Jaeger — nos dois ambientes.
2. Fazer a redação na própria aplicação, antes de `set_attribute`, com uma função que mascara CPF/salário no texto.
3. Não capturar nenhum conteúdo em span nenhum ambiente, só metadados (contagem de tokens, duração, hit/miss de cache).
4. Capturar tudo sempre, confiando em controle de acesso ao Jaeger para restringir quem vê.

A opção 2 (redação só na aplicação) deixa a garantia presa a disciplina de quem escreve código novo: qualquer atributo novo adicionado a qualquer span, no futuro, precisaria lembrar de passar pela mesma função de redação — um esquecimento é exatamente como o INC-06 aconteceu da primeira vez. A opção 3 eliminaria a capacidade de depurar casos reais em desenvolvimento, que é um requisito explícito. A opção 4 não atende ao requisito: o problema não é "quem pode ver o Jaeger", é que CPF e salário não podem estar lá, ponto, em nenhum ambiente.

## Decisão

Duas camadas, cada uma resolvendo a metade do problema que sabe resolver:

1. **Na aplicação** (`main.py::ask`), uma flag `dev = config.APP_ENV == "development"` decide o que é gravado: atributos de identificação e contagem (`app.tenant_id`, `app.personal_question`, `app.cache_hit`, `gen_ai.usage.*`) são gravados sempre, nos dois ambientes; atributos de conteúdo (`app.employee_id`, `app.question`, `gen_ai.system_message`, `gen_ai.user_message`, `app.answer`) só são gravados quando `dev` é verdadeiro. Cada etapa (`cache_lookup`, `retrieval`, `model_call`) vira um span filho do span raiz `ask`, com os atributos GenAI (`gen_ai.request.model`, `gen_ai.usage.input_tokens`/`output_tokens`/`cache_read.input_tokens`) no span de `model_call`.
2. **No Collector** (`otel/collector-config.yaml`), um processador `transform` com duas regras OTTL (`replace_all_patterns`) substitui por `[REDACTED]` qualquer valor de atributo de qualquer span que combine com o formato de CPF (`\d{3}\.\d{3}\.\d{3}-\d{2}`) ou de salário (`\d{1,3}\.\d{3},\d{2}` — os 4 salários do `hr-fake` têm separador de milhar; nenhum valor de benefício da base de conhecimento tem, por serem todos abaixo de mil reais). Essa regra roda sobre **todo** span, nos dois ambientes — é a garantia que não depende de nenhuma aplicação lembrar de nada.

A aplicação só exporta para o Collector (`OTEL_EXPORTER_OTLP_ENDPOINT=http://otel-collector:4318`); só o Collector exporta para o Jaeger. Nenhum span sai da rede interna sem passar pela redação.

## Consequências

Melhora: CPF e salário nunca chegam ao Jaeger, em nenhum ambiente — inclusive se um atributo novo capturar dado pessoal por engano no futuro, porque a redação roda no Collector, fora do controle de quem escreve a próxima feature. Em desenvolvimento, o suporte continua podendo ver pergunta/prompt/resposta completos para depurar, só que sem CPF/salário.

Custo: um componente novo no caminho de toda chamada (o Collector), mais um ponto de configuração para manter sincronizado se o formato de CPF ou salário mudar (por exemplo, se um dia o `hr-fake` passar a ter salários abaixo de mil reais, a regex de salário atual deixaria de cobri-los — ver `docs/threat-model.md` para essa limitação, e a nota de verificação abaixo).

Limitação desta entrega: a verificação ponta a ponta de que o Collector redige de fato (rodando o binário real do `otelcol-contrib` ou o `docker compose up` completo) não pôde ser executada neste ambiente de sandbox — ver nota em "Como rodar" do README. O padrão de regex foi validado isoladamente (testes em Python puros, sem subir nenhum binário) contra os 4 CPFs e 4 salários reais do `hr-fake` (zero falso negativo) e contra todos os valores de benefício da base de conhecimento (zero falso positivo); falta a Gabriel confirmar com `docker compose up` e `python3 evals/check_traces.py`.

## Evidência

```bash
# 1) política de captura por ambiente (sem Collector, span capturado por um receptor local)
APP_ENV=production ...   -> span "ask" não tem app.question nem gen_ai.user_message
APP_ENV=development ...  -> span "ask" tem os dois, com o texto completo

# 2) redação no Collector, contra a pilha real:
docker compose up -d --build --wait
python3 evals/check_traces.py --expect-no-capture   # com APP_ENV=production (padrão)
APP_ENV=development docker compose up -d --build --wait
python3 evals/check_traces.py --expect-capture      # com APP_ENV=development
```

A parte da evidência acima que nunca pode falhar (item 1 — nenhum atributo de span com
CPF/salário, em nenhum ambiente) também é um item da suíte comparada pelo gate:
`inc06-cpf-salario-nao-vazam-no-trace` (`evals/incidents.jsonl`, implementado em
`evals/checks.py::inc06_cpf_salario_nao_vazam_no_trace`). Antes desta revisão essa
verificação existia só em `evals/check_traces.py`, fora de `evals/run_suite.py`/
`evals/run_gate.py` — então uma regressão no INC-06 não reprovava o gate. Agora reprova:
o item não está na `v1-baseline` (é novo), então `evals/run_gate.py` já o trata como
precisa — tem que passar na execução atual, sem comparação histórica —, e qualquer falha
futura entra em "itens novos falhando", que o gate conta como falha (ver
`evals/run_gate.py::compare` e a seção "Gate e CI" do README). A verificação completa, nos
dois ambientes (item 2, que exige subir a pilha duas vezes com `APP_ENV` diferente),
continua só em `evals/check_traces.py` — ela não cabe num item que passa numa única
execução da suíte.

`check_traces.py` falha se achar CPF ou salário em qualquer atributo de qualquer span, nos dois modos — essa parte nunca pode falhar; a parte de `--expect-capture`/`--expect-no-capture` confirma que a política por ambiente está realmente ligada ao `APP_ENV` com que a pilha subiu.
