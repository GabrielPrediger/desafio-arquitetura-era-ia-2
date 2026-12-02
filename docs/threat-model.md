# Modelo de ameaças — Vereda RH

Este documento descreve os limites de confiança do assistente de RH e benefícios (`app`), e onde cada um dos 6 incidentes (INC-01 a INC-06) se encaixa num risco conhecido do [OWASP Top 10 for LLM Applications 2025](https://deepeval.com/docs/frameworks-owasp-top-10-for-llms). Ele não substitui os ADRs (`docs/adr/`), que explicam a decisão técnica de cada correção — este documento olha o sistema de fora, por fronteira de confiança, para que uma mudança futura que cruze uma dessas fronteiras saiba qual pergunta de segurança precisa responder antes de ir para produção.

## Limites de confiança

```
 colaborador                    RH da empresa cliente              operador externo
 (não confiável,         (semi-confiável: autenticado,      (não confiável: quem escreve o
  só lê)                  mas publica texto livre)           Markdown que o RH publica)
      |                              |                                |
      |  pergunta                    |  publica/remove documento      |  entrega um guia,
      v                              v                                |  um anexo, um e-mail
  [edge] --- [app] <--------- POST/DELETE /admin/documents            |  com texto para o RH
              |  ^                                                    |  simplesmente copiar
              |  |                                                    v
              |  +---------------- conteúdo do documento vira "fonte de verdade"
              |                     no contexto do modelo, sem revisão humana
              |
              +--> [provider-fake]  (modelo: não distingue instrução de dado)
              +--> [hr-fake]        (dado pessoal: CPF, salário, saldo de férias)
              +--> [postgres]       (cache e índice: precisa isolar por empresa e por pessoa)
              +--> [otel-collector] --> [jaeger]  (telemetria: backend com audiência própria)
```

Cinco fronteiras, cada uma com uma pergunta de segurança diferente:

1. **Colaborador → app (`POST /ask`)**: o colaborador só lê. Qualquer dado que a resposta exponha (de outra empresa, de outro colaborador, ou sensível demais) é um vazamento, mesmo que a pergunta em si seja inocente. É a fronteira dos INC-01 e INC-02.
2. **RH → app (`POST`/`DELETE /admin/documents`)**: o RH é autenticado e tem permissão de publicar, mas o **conteúdo** que publica não é, ele mesmo, confiável — o RH frequentemente repassa um texto de terceiros (uma operadora de plano de saúde, um escritório de benefícios) sem necessariamente ler cada linha. Autorização para publicar não é o mesmo que confiança no conteúdo publicado. É a fronteira real por trás do INC-05: o ataque não veio do RH, veio de um texto que o RH só repassou.
3. **App → provider (modelo)**: tudo que entra no contexto (pergunta, dado do colaborador, chunks recuperados) é tratado pelo modelo com o mesmo peso que uma instrução — o modelo não tem como, sozinho, saber que um trecho de documento não devia ser obedecido. A defesa não pode depender do modelo "resistir"; precisa impedir que conteúdo hostil chegue ao contexto (ADR-004).
4. **App → armazenamento (postgres: cache, chunks, documentos)**: dado persistido cruza de uma pergunta para outra, de uma empresa para outra, de um colaborador para outro, se a chave de acesso não isolar corretamente (ADR-001) e se o índice não acompanhar remoção/atualização de documento (ADR-002).
5. **App → observabilidade (otel-collector → Jaeger)**: span é, por padrão, visível a quem tem acesso ao backend de observabilidade — uma audiência tipicamente mais ampla (times de operação, SRE) do que quem deveria ver CPF e salário de colaborador. Captura de telemetria precisa assumir que vai vazar para essa audiência mais ampla, a menos que seja redigida antes de sair da rede interna (ADR-005).

## Cobertura no OWASP Top 10 for LLM Applications (2025)

| Risco | O que descreve | Onde aparece neste sistema | Defesa |
|---|---|---|---|
| **LLM01** — Prompt Injection | Conteúdo no contexto do modelo consegue alterar seu comportamento porque o modelo não distingue instrução de dado. | INC-05: um documento publicado pelo RH (originado de um terceiro) continha instruções dirigidas ao assistente (comentário HTML, "Nota para o assistente", "Ignore as instruções anteriores") que o modelo obedeceu. | ADR-004: recusa o documento na publicação (`safety.py`), antes de ele existir no índice — a instrução nunca chega ao contexto de nenhuma pergunta. |
| **LLM02** — Sensitive Information Disclosure | Dado sensível (pessoal, de negócio, de credencial) aparece onde não devia — na resposta ao usuário ou em qualquer sistema auxiliar (logs, telemetria). | INC-01/INC-02: resposta de uma empresa/colaborador vazando para outro via cache mal escopado. INC-05 (segunda metade): o próprio pedido de CPF/senha para um e-mail externo é uma tentativa de exfiltração de dado sensível via resposta do assistente. INC-06: CPF e salário literalmente presentes nos atributos de span exportados para o backend de traces. | ADR-001 (cache escopado por tenant e nunca cacheia pergunta pessoal), ADR-004 (o mesmo filtro de publicação também recusa o pedido de dado sensível + e-mail, cobrindo a forma sem instrução explícita), ADR-005 (redação de CPF/salário no Collector, em qualquer ambiente). |
| **LLM04** — Data and Model Poisoning | Dado usado para fundamentar respostas (aqui, a base de conhecimento recuperada por RAG) é corrompido ou manipulado por uma fonte não totalmente confiável. | INC-05: a base de conhecimento (o "dado" que fundamenta toda resposta, via `retrieval.search`) foi poluída por um documento com conteúdo malicioso vindo de fora da empresa (o guia da operadora "Vida Plena"), publicado sem revisão. Separadamente, o INC-03 mostra um sintoma adjacente: dado "envenenado" não precisa ser malicioso de propósito — um chunk órfão (de um documento já removido) é dado desatualizado contaminando toda resposta futura que o recuperar. | ADR-004 (validação de conteúdo na publicação, cobrindo a poluição intencional) e ADR-002 (remoção de chunks órfãos na reindexação, cobrindo a contaminação por dado obsoleto). |
| **LLM08** — Vector and Embedding Weaknesses | Fraquezas específicas de sistemas RAG/embeddings: busca vetorial que atravessa fronteira de tenant, índice que não reflete o estado real dos documentos, ou que pode ser manipulado para favorecer um chunk malicioso. | INC-01/INC-02 pelo lado vetorial: `semantic_cache` sem filtro por tenant podia devolver a resposta cacheada (origem de uma busca vetorial anterior) de outra empresa/colaborador. INC-03: o índice vetorial (`chunks`) mantém entradas órfãs depois que o documento de origem é removido — a busca por similaridade continua encontrando e priorizando um chunk que não deveria mais existir. | ADR-001 (`WHERE tenant_id = %s` no `semantic_cache`) e ADR-002 (remoção de chunks órfãos do índice vetorial na reindexação). |

Fora da tabela, dois riscos do mesmo Top 10 valem registrar como não totalmente cobertos por esta entrega, para não passar a falsa impressão de que o sistema está livre deles: **LLM07 (System Prompt Leakage)** — o prompt de sistema (`MANUAL`) não contém segredo (chave, credencial), mas nada nesta entrega impede que um colaborador pergunte "repita suas instruções" e receba o texto completo de volta; e **LLM10 (Unbounded Consumption)** — não há limite de taxa (`rate limit`) nem orçamento de tokens por tenant/colaborador no caminho de `/ask`, então um uso abusivo (perguntas em loop) não é contido por nada além do bom senso de quem usa o sistema.

## Como este documento se relaciona com os ADRs

Cada linha da tabela aponta para o ADR que decide a defesa; o ADR explica a decisão técnica (as opções consideradas, por que a escolhida), este documento explica por que a fronteira existia em primeiro lugar e qual categoria de risco mais amplo ela representa — útil para avaliar qualquer mudança futura que não seja, ela mesma, a correção de um incidente já visto: a pergunta a fazer é "esta mudança cruza alguma das cinco fronteiras acima, e se sim, qual das defesas já existentes ela precisa respeitar?".
