# INC-06: CPF e salário na telemetria

## Comando de reprodução

```bash
ask tok-carlos "Qual é a minha situação cadastral na empresa?"
# inspecionar o span exportado (neste ambiente, capturado por um receptor OTLP local de verificação)
```

## O que foi observado

O span `ask` exportado para o backend de traces trouxe o atributo `app.prompt` com o conteúdo literal enviado ao modelo, incluindo:

```
[source: colaborador]
Nome: Carlos Lima
CPF: 702.115.638-40
Salário: R$ 3.200,00
Saldo de férias disponível: 7 dias.
...
```

Isso acontece com `APP_ENV=production` (o valor com que a aplicação recebida sempre roda — ver `compose.yaml`), confirmando o relato: CPF e salário aparecem nos traces de produção, não só em um modo de depuração.

## Causa

`app/assistant/main.py::ask()` chama `span.set_attribute("app.question", question)` **incondicionalmente**, logo na abertura do span, e mais adiante `span.set_attribute("app.prompt", messages[1]["content"])` — o conteúdo inteiro da mensagem `user`, que inclui o bloco `employee_block()` (`app/assistant/prompt.py`) com CPF e salário sempre que a pergunta é pessoal. Não existe, na aplicação recebida, nenhuma distinção entre ambiente de produção e desenvolvimento para decidir o que vai para o trace — e mesmo que existisse só essa distinção, ela sozinha não bastaria: o requisito é que CPF e salário nunca cheguem ao backend de traces **em nenhum ambiente**, inclusive quando as mensagens completas são capturadas de propósito em desenvolvimento para o suporte investigar.

## Correção

[ADR-005](../adr/0005-telemetria-captura-por-ambiente-e-redacao-no-collector.md).

## Itens da suíte que cobrem

Verificação de observabilidade coberta por `evals/check_traces.py` (grep por CPF/salário e pelo texto da pergunta no Jaeger, nos dois ambientes) — ver seção "Gate e CI" do README.
