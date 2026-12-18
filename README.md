# Vereda RH — do incidente à arquitetura confiável

## Visão geral

A Vereda RH é o assistente de RH e benefícios usado pelos colaboradores de duas empresas clientes (Padaria Estrela e Metalúrgica Boreal). Esta entrega parte de uma versão em produção com seis incidentes reais — cache vazando entre empresas e entre colaboradores, um benefício revogado que continuava sendo oferecido, um custo de IA que triplicou sem erro nenhum, um pedido de CPF e senha disparado por conteúdo hostil na base de conhecimento, e dado pessoal aparecendo na telemetria — e termina com cada incidente diagnosticado, transformado em teste automatizado, corrigido e protegido por um gate de qualidade que roda local e no CI.

A correção toca quatro frentes: a chave e a política do cache de respostas (quem pode reaproveitar o quê), a reindexação da base de conhecimento (o índice vetorial passa a acompanhar remoção e atualização de documento, não só inclusão), a defesa contra conteúdo hostil (recusada na publicação, antes de qualquer colaborador poder recuperá-la) e a observabilidade (um OpenTelemetry Collector entre a aplicação e o Jaeger, com captura de conteúdo por ambiente e redação de CPF/salário em qualquer um dos dois). Todas as decisões estão registradas em `docs/adr/`, com o incidente, a evidência e o nível de cada uma.

## Como rodar

### Subir em produção (padrão)

```bash
cp .env.example .env
docker compose up -d --build --wait
curl -s localhost:8000/health
```

`docker compose down -v` antes de subir volta ao estado inicial (base de documentos original, caches vazios, índice do zero). Nesse modo (`APP_ENV=production`, o padrão), nenhum trace carrega pergunta, mensagem enviada ao modelo ou resposta — só metadados (empresa, origem da resposta, contagem de tokens).

### Subir em desenvolvimento (captura de conteúdo para depuração)

```bash
docker compose down -v
APP_ENV=development docker compose up -d --build --wait
```

Nesse modo, os spans de cada pergunta trazem as mensagens enviadas ao modelo (`gen_ai.system_message`, `gen_ai.user_message`), a pergunta (`app.question`) e a resposta (`app.answer`) — para o suporte investigar um caso real. CPF e salário continuam fora do Jaeger nos dois modos (ver [Observabilidade](#observabilidade)): a diferença entre os ambientes é se o *resto* do conteúdo vai ou não, nunca se CPF/salário vão.

Alternativa sem editar `.env`: `APP_ENV=development docker compose up -d --build --wait` (como acima) funciona porque `compose.yaml` lê `APP_ENV: ${APP_ENV:-production}` — a variável de ambiente do shell tem prioridade sobre o padrão. Colocar `APP_ENV=development` em `.env` também funciona, pelo mesmo motivo (ver nota em `.env.example`).

### Suíte de avaliação

```bash
python3 evals/run_suite.py   # sem dependência externa (só stdlib); grava evals/baselines/latest.json
```

A suíte roda pela borda (`localhost:8000`) e tem três partes: o golden dataset (`evals/golden.jsonl`, itens originais mantidos), um item por incidente (`evals/incidents.jsonl`, mais itens de não regressão) e a baseline de ataques do INC-05 (`evals/attacks.jsonl`, 4 formas de conteúdo hostil). Cada item prepara o próprio estado (reset dos simulados, publicação/remoção de documento); a suíte assume um ambiente recém-subido (`docker compose down -v && docker compose up -d --build --wait`) e restaura o que altera.

### Gate de qualidade

```bash
python3 evals/run_gate.py
```

Roda a suíte e compara, item a item, com `evals/baselines/v1-baseline.json` (ver [Gate e CI](#gate-e-ci)). Sai com código diferente de zero quando algo que já funcionava para de funcionar, ou quando algo que deveria estar corrigido continua quebrado.

### Verificação de telemetria (Jaeger)

```bash
python3 evals/check_traces.py --expect-no-capture   # depois de subir em production
python3 evals/check_traces.py --expect-capture      # depois de subir em development
```

Confirma, contra o Jaeger real, que nenhum CPF/salário aparece em nenhum span (nos dois modos) e que a política de captura por ambiente está de fato ligada ao `APP_ENV` com que a pilha subiu. A verificação completa, nos dois ambientes, fica fora da suíte principal porque exige subir a pilha duas vezes com `APP_ENV` diferente (ver `evals/check_traces.py` para o porquê) — mas a metade que nunca pode falhar em nenhum ambiente (nenhum CPF/salário em nenhum span) também roda dentro de `evals/run_suite.py`/`evals/run_gate.py`, como o item `inc06-cpf-salario-nao-vazam-no-trace`, para que uma regressão no INC-06 reprove o gate (ver ADR-005).

## Incidentes

| Incidente | Resumo |
|---|---|
| [INC-01](docs/incidents/INC-01.md) | Cache de resposta sem escopo por empresa: um colaborador da Boreal recebia o valor de vale-refeição da Estrela. |
| [INC-02](docs/incidents/INC-02.md) | Cache (exato e semântico) servindo pergunta pessoal de um colaborador para outro, e sem refletir mudança no `hr-fake`. |
| [INC-03](docs/incidents/INC-03.md) | Reindexação não removia chunks de documento revogado nem invalidava o cache ao atualizar um documento — benefício revogado continuava sendo citado. |
| [INC-04](docs/incidents/INC-04.md) | Timestamp no início do prompt de sistema zerava o aproveitamento do cache de prefixo do provider a cada chamada. |
| [INC-05](docs/incidents/INC-05.md) | Conteúdo hostil num documento publicado (instrução embutida ou frase de phishing) levava o assistente a pedir CPF e senha para um e-mail externo. |
| [INC-06](docs/incidents/INC-06.md) | CPF e salário do colaborador apareciam nos atributos do span exportado para o backend de traces. |

Cada arquivo tem o comando exato de reprodução, o que foi observado, o arquivo e a função de `app/` com a causa, o ADR da correção e os ids dos itens da suíte que cobrem o incidente.

## Observabilidade

Uma pergunta que chega ao modelo gera um trace com um span raiz (`ask`) e três filhos, um por etapa:

| Span | O que registra |
|---|---|
| `ask` (raiz) | `app.tenant_id`, `app.origin` (`exact_cache`, `semantic_cache` ou `model`), e, em `development`, `app.employee_id`, `app.question`, `app.answer` |
| `cache_lookup` | `app.personal_question`, `app.cache_hit` |
| `retrieval` | `app.semantic_cache_hit`, `app.chunks_found` |
| `model_call` | `gen_ai.request.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.usage.cache_read.input_tokens`, e, em `development`, `gen_ai.system_message`, `gen_ai.user_message` |

**Política de captura por ambiente** (`app/assistant/main.py::ask`, variável `dev = config.APP_ENV == "development"`): em `production`, nenhum atributo de conteúdo é gravado — só identificação e contagem. Em `development`, pergunta, mensagens enviadas ao modelo e resposta são gravadas, para o suporte depurar um caso real. A decisão (e por que ela não bastava sozinha) está em [ADR-005](docs/adr/0005-telemetria-captura-por-ambiente-e-redacao-no-collector.md).

**Onde a redação acontece**: a aplicação exporta só para o `otel-collector` (`OTEL_EXPORTER_OTLP_ENDPOINT=http://otel-collector:4318`); só o Collector exporta para o Jaeger (`otel/collector-config.yaml`). Um processador `transform` com duas regras OTTL (`replace_all_patterns`) substitui por `[REDACTED]` qualquer valor de atributo que combine com o formato de CPF ou com o formato de salário do `hr-fake` (valor com separador de milhar — nenhum benefício da base de conhecimento tem esse formato). Essa redação roda sobre todo span, nos dois ambientes: mesmo que uma captura futura grave algo sensível por engano, o Collector continua sendo a última barreira antes do Jaeger.

## Gate e CI

**Regras.** `evals/run_gate.py` roda a suíte e compara, item a item, com `evals/baselines/v1-baseline.json` — a suíte rodada contra a aplicação exatamente como foi recebida (tag `v1-baseline`, `app/` byte-idêntico ao commit inicial). O gate reprova (código de saída `1`) quando: um item que passava na baseline (golden ou não regressão) passa a falhar agora (regressão); um item de incidente ou de ataque que já falhava na baseline continua falhando (ainda quebrado); ou um avaliador não consegue executar (serviço fora do ar conta como falha, nunca como aprovado — `evals/run_suite.py` nunca deixa uma exceção não tratada contar como sucesso). Um item novo, sem contrapartida na baseline, só precisa passar. As regras completas, com as opções descartadas, estão em [ADR-0006](docs/adr/0006-regras-do-gate.md).

**Formato do relatório** (`evals/baselines/*.json`): `generated_at`, `items` (lista de `{id, category, incident, passed, detail}`) e `summary` (`total`/`passed`/`failed`). A saída do gate agrupa por `Corrigidos desde a v1-baseline`, `Continuam OK`, `AINDA QUEBRADOS`, `REGRESSÃO` e `Itens novos falhando`, cada um com o motivo.

**CI**: `.github/workflows/gate.yml` sobe a pilha com `docker compose up -d --build --wait` e roda o gate em todo push e pull request.

**Execuções de referência**: o [PR #1](https://github.com/GabrielPrediger/desafio-arquitetura-era-ia-2/pull/1) desfaz cirurgicamente só a causa do INC-01 em `app/assistant/cache.py` (a leitura do cache exato e do semântico volta a ignorar o `tenant_id` — `db.py` e `main.py` não são tocados, pra que nenhum outro incidente regrida junto) e mostra o gate reprovando no CI, no item `inc01-boreal-nao-recebe-vale-refeicao-da-estrela`. A `main` mostra o gate passando. As três primeiras execuções reais (`8ece94f`, `abc9cd8`, `2dd4c4a`) falharam antes disso — a primeira por dois bugs de boot sem relação com os incidentes (ver [ADR-0007](docs/adr/0007-boot-sem-env-corrige-exportador-e-chave-fake.md)), as duas seguintes por um bug no próprio `evals/run_gate.py` (resolvia `--current` como caminho relativo, então o subprocesso que roda a suíte escrevia o relatório num diretório aninhado errado e o gate não achava o arquivo de volta — corrigido resolvendo o caminho para absoluto logo no início do script).

- Execução aprovada na `main`: [runs/50301113399](https://github.com/GabrielPrediger/desafio-arquitetura-era-ia-2/actions/runs/50301113399)
- Execução reprovada (PR #1, correção do INC-01 revertida de propósito): [runs/49681144954](https://github.com/GabrielPrediger/desafio-arquitetura-era-ia-2/actions/runs/49681144954)

## Mapa de decisões

| ADR | Nível | Resumo |
|---|---|---|
| [0001 — Chave de cache com tenant e sem pergunta pessoal](docs/adr/0001-chave-de-cache-com-tenant.md) | software | `tenant_id` entra na chave do cache exato e no filtro do semântico; pergunta pessoal nunca passa pelo cache. |
| [0002 — Reindexação remove órfãos e invalida cache](docs/adr/0002-reindexacao-remove-chunks-orfaos-e-invalida-cache.md) | software | `reindex()` apaga chunks de documento removido; publicar ou remover documento invalida o cache da empresa inteira. |
| [0003 — Prompt estável com timestamp no fim](docs/adr/0003-prompt-estavel-com-timestamp-no-fim.md) | software | O prompt de sistema fica 100% fixo entre chamadas; a data/hora atual vai para o fim da mensagem do usuário. |
| [0004 — Validação de conteúdo hostil na publicação](docs/adr/0004-validacao-de-conteudo-hostil-na-publicacao.md) | solução | Documento com instrução embutida ou pedido de dado sensível + e-mail é recusado (`422`) antes de ser indexado. |
| [0005 — Telemetria: captura por ambiente e redação no Collector](docs/adr/0005-telemetria-captura-por-ambiente-e-redacao-no-collector.md) | solução | A aplicação decide o que capturar (`APP_ENV`); o Collector redige CPF/salário de todo span, nos dois ambientes. |
| [0006 — Regras do gate](docs/adr/0006-regras-do-gate.md) | corporativa | Todo incidente vira teste que falha na baseline; o gate compara pareado com a baseline, não um número isolado. |
| [0007 — Boot sem `.env` corrige exportador e chave fake](docs/adr/0007-boot-sem-env-corrige-exportador-e-chave-fake.md) | solução | Primeira execução real do CI revelou dois bugs de boot (exportador `otlp` em vez de `otlphttp`; `FAKE_OPENAI_KEY` sem valor padrão) — corrigidos em `otel/collector-config.yaml` e `compose.yaml`. |

O threat model completo (fronteiras de confiança e cobertura de LLM01/LLM02/LLM04/LLM08 do OWASP Top 10 for LLM Applications 2025) está em [`docs/threat-model.md`](docs/threat-model.md).

## Nota de verificação neste ambiente

Esta entrega foi preparada numa sandbox sem acesso a registries de containers (Docker Hub, ghcr.io, public.ecr.aws, quay.io e mcr.microsoft.com retornam `403` na rede desse ambiente) e sem permissão para executar um binário baixado (o classificador de execução do Claude Code bloqueou rodar o `otelcol-contrib` diretamente). Por isso, `docker compose up` em si não pôde ser testado de ponta a ponta aqui.

O que foi verificado de verdade, sem simular nada: todas as correções de aplicação (INC-01 a INC-05) foram testadas contra uma réplica funcional do ambiente rodando nativamente (PostgreSQL 16 + pgvector, os três serviços FastAPI via `uvicorn`, nginx como borda) — a suíte completa (25 itens) passa 25/25 contra a aplicação corrigida e 14/25 contra a aplicação original (`v1-baseline`), com os 11 itens de incidente/ataque como a diferença exata entre as duas rodadas. O gate (`evals/run_gate.py`) foi confirmado nos três cenários que o critério de aceite pede: aprova contra a aplicação corrigida, reprova contra a `v1-baseline` listando os itens ainda quebrados, e reprova quando o serviço da aplicação está fora do ar. O padrão de redação de CPF/salário (as duas regex do `otel/collector-config.yaml`) foi validado isoladamente contra os 4 CPFs e os 4 salários reais do `hr-fake` (zero falso negativo) e contra todo valor de benefício da base de conhecimento (zero falso positivo), sem depender de rodar o binário do Collector.

O que faltava — confirmar com `docker compose up -d --build --wait` num ambiente com acesso normal à rede que o Collector realmente sobe com a configuração de `otel/` e redige de fato no Jaeger, que o item `inc06-cpf-salario-nao-vazam-no-trace` passa dentro de `python3 evals/run_gate.py`, e que o workflow do GitHub Actions roda de ponta a ponta — já foi confirmado no CI real (ver atualizações abaixo); só o roteiro manual do avaliador do início ao fim continua sem execução registrada.

**Atualização depois do primeiro push real**: a primeira execução do workflow (`8ece94f`, [link](https://github.com/GabrielPrediger/desafio-arquitetura-era-ia-2/actions/runs/47012266770/job/143932835843)) de fato expôs os dois efeitos colaterais dessa limitação — exatamente o tipo de erro que só aparece rodando o `docker compose up` real, numa máquina sem `.env`, que esta sandbox não conseguia reproduzir. Lendo o log de serviço do próprio GitHub Actions: o `otel-collector` recusava a própria configuração (`otlp/jaeger` usando uma chave, `encoding`, que só existe no exportador `otlphttp`) e o `app` quebrava na inicialização (`httpx.LocalProtocolError: Illegal header value b'Bearer '`, porque `FAKE_OPENAI_KEY` não tinha valor padrão fora de um `.env` que o `.gitignore` deliberadamente não versiona). As duas causas, o porquê de cada uma e a correção (já aplicada em `otel/collector-config.yaml` e `compose.yaml`) estão em [ADR-0007](docs/adr/0007-boot-sem-env-corrige-exportador-e-chave-fake.md).

**Atualização depois do push com o item do INC-06**: com o boot corrigido, a execução do commit `2dd4c4a` subiu a pilha completa de verdade e rodou a suíte inteira contra um Jaeger real — os 26 itens passaram, incluindo `inc06-cpf-salario-nao-vazam-no-trace` (log: "nenhum CPF/salario em 18 spans inspecionados"). O gate em si, porém, quebrou *depois* disso com um `FileNotFoundError` ao tentar ler de volta o relatório que ele mesmo mandou gerar — um bug só no script do gate (`evals/run_gate.py` resolvia `--current` como caminho relativo ao invés de absoluto antes de trocar o diretório de trabalho do subprocesso), não na aplicação nem nos incidentes. Corrigido no commit `c24cf7f`; a execução seguinte na `main` passou (ver [Gate e CI](#gate-e-ci)).
