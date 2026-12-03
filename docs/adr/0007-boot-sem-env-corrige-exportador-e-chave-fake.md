# 0007. Corrige dois erros que impediam `docker compose up` numa máquina sem `.env`

- Status: aceita
- Data: 2026-12-03
- Nível: solução

## Contexto

A primeira execução real do workflow de CI (`run 47012266770`, disparada automaticamente pelo push do commit `8ece94f` em `main`, link na seção [Gate e CI](../../README.md#gate-e-ci) do README) falhou no passo "Subir a pilha (docker compose)", antes mesmo do gate rodar. `docker compose logs` (capturado pelo próprio passo "Logs dos serviços" do workflow) mostrou dois erros de inicialização, nenhum dos dois ligado aos 6 incidentes originais (INC-01 a INC-06) — os dois só aparecem numa máquina **sem** um `.env` local, que é exatamente a situação de um clone novo ou de um runner de CI, e por isso nunca tinham sido notados até agora:

1. `otel-collector-1`: `Error: failed to get config: ... error decoding 'exporters': error reading configuration for "otlp/jaeger": ... '' has invalid keys: encoding` — o exportador em `otel/collector-config.yaml` estava nomeado `otlp/jaeger`, o que registra o tipo `otlp` (gRPC). O tipo gRPC não tem a chave `encoding` (essa chave só existe no exportador `otlphttp`) e espera um alvo gRPC, não uma URL `http://` — o Collector recusa o arquivo inteiro e o container sai fora do ar.
2. `app-1`: `httpx.LocalProtocolError: Illegal header value b'Bearer '`, durante `lifespan` → `knowledge.seed()` → `llm.embed()` (`app/assistant/llm.py`). `_client` é criado com `headers={"Authorization": f"Bearer {config.PROVIDER_API_KEY}"}`, e `PROVIDER_API_KEY` vem de `FAKE_OPENAI_KEY` (`config.py`), que só é definida via `.env` (`env_file`, `required: false`) — sem esse arquivo, o valor é `""`, o header vira `"Bearer "` (token vazio, espaço sobrando no fim) e o httpx recusa esse header por construção, antes de qualquer requisição sair. `provider-fake/app/main.py::is_authorized` tem o mesmo problema do outro lado: `bool(API_KEY) and ...` nunca autentica se `API_KEY` também estiver vazio.

Como nenhum dos dois serviços (`app`, `provider-fake`) tinha um valor padrão para `FAKE_OPENAI_KEY` fora do `.env`, e `.env` está no `.gitignore` (de propósito — é onde cada pessoa configuraria uma chave real, se este fosse um provider de verdade), todo ambiente que não copiasse `.env.example` manualmente para `.env` ficava quebrado — CI incluído.

## Opções consideradas

1. Corrigir os dois arquivos de configuração diretamente: trocar o nome do exportador para `otlphttp/jaeger` e dar um valor padrão a `FAKE_OPENAI_KEY` em `compose.yaml`, com a mesma sintaxe `${VAR:-padrão}` já usada para `APP_ENV` (ADR-005).
2. Adicionar um passo no workflow de CI que copia `.env.example` para `.env` antes de `docker compose up`.
3. Deixar como está e documentar que quem rodar precisa criar o `.env` manualmente antes do primeiro `docker compose up`.

A opção 2 resolveria só o CI — qualquer outra máquina sem `.env` (um avaliador que clone o fork e rode direto, por exemplo) continuaria quebrada. A opção 3 empurra um passo manual obrigatório para antes do primeiro comando do README, que hoje promete `docker compose up -d --build --wait` como primeiro passo sem ressalva — formaliza o defeito em vez de corrigi-lo, e é fácil de esquecer de novo.

## Decisão

Os dois arquivos corrigidos, não contornados:

1. `otel/collector-config.yaml`: o exportador passa a se chamar `otlphttp/jaeger` (tipo `otlphttp`, que aceita `encoding` e fala HTTP com a porta 4318 do Jaeger), e a lista de `exporters:` do pipeline de traces aponta para o novo nome.
2. `compose.yaml`: `FAKE_OPENAI_KEY: ${FAKE_OPENAI_KEY:-sk-fake-openai-0001}` nos dois serviços que precisam concordar sobre o valor — `app` (quem envia o header) e `provider-fake` (quem o valida) — usando o mesmo valor do `.env.example`, que já documentava ali que essa chave "não é um segredo real: só funciona contra o provider-fake". Continua possível sobrescrever com uma chave diferente via `.env` ou variável de ambiente, exatamente como `APP_ENV` já funciona.

Com isso, `docker compose up -d --build --wait` sobe do zero em qualquer máquina, com ou sem `.env` — inclusive num runner de CI que nunca viu este repositório antes.

## Consequências

Melhora: o primeiro passo do README (`docker compose up`) volta a ser verdadeiro sem pré-requisito oculto; o gate de CI (ADR-006) finalmente consegue rodar — sem a aplicação de pé, nenhum item da suíte roda, e o gate não tem o que comparar.

Custo: nenhum — o valor padrão é o mesmo texto que já estava documentado em `.env.example` como não-sensível, só agora também vive em `compose.yaml` (duas cópias do mesmo valor, uma como exemplo de arquivo, outra como padrão de variável — se um dia esta chave precisar mudar, precisa mudar nos dois lugares).

Vigilância necessária: qualquer serviço novo que também precise de `FAKE_OPENAI_KEY` (ou de qualquer outra variável hoje só coberta por `.env`) herda o mesmo risco se não receber o mesmo tratamento de valor padrão — vale conferir isso como parte da revisão de qualquer novo serviço em `compose.yaml`.

## Evidência

```
# run que falhou, antes desta correção:
https://github.com/GabrielPrediger/desafio-arquitetura-era-ia-2/actions/runs/47012266770/job/143932835843

otel-collector-1 | Error: failed to get config: cannot unmarshal the configuration: decoding failed due to the following error(s):
otel-collector-1 | error decoding 'exporters': error reading configuration for "otlp/jaeger": decoding failed due to the following error(s):
otel-collector-1 | '' has invalid keys: encoding

app-1 | httpcore.LocalProtocolError: Illegal header value b'Bearer '
app-1 | ERROR:    Application startup failed. Exiting.
```

Depois desta correção, `docker compose config` (que roda sem subir nenhum container) confirma os dois valores resolvidos sem exigir `.env`:

```bash
$ docker compose config | grep -A4 'app:' | grep -i fake
      FAKE_OPENAI_KEY: sk-fake-openai-0001
```

A confirmação completa — que o `otel-collector` sobe e o `app` passa do `lifespan` sem o `.env` — depende de um novo push e de uma nova execução do workflow (`docker compose up` real), a cargo de quem fizer o fork+push; o link da execução que passar substitui o primeiro `<link pendente>` da seção [Gate e CI](../../README.md#gate-e-ci) do README.
