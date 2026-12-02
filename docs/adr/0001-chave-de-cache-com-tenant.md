# 0001. Incluir o tenant_id na chave do cache e nunca cachear pergunta pessoal

- Status: aceita
- Data: 2026-12-02
- Nível: software

## Contexto

O cache exato (`answer_cache`) e o semântico (`semantic_cache`) eram chaveados só pela pergunta (e, no semântico, pela proximidade vetorial da pergunta). Nenhuma das duas chaves carregava de qual empresa cliente a pergunta tinha vindo.

Isso causou o INC-01: Bruno, colaborador da Metalúrgica Boreal, recebeu a resposta sobre vale-refeição da Padaria Estrela (R$ 35,00 por dia útil), porque a mesma pergunta normalizada ("quanto é o vale-refeição?") já estava cacheada a partir de uma pergunta anterior de um colaborador da Estrela — ver `docs/incidents/INC-01.md` para o comando de reprodução e a resposta capturada. O mesmo mecanismo, pelo lado do cache semântico, também respondia com dados de outro colaborador quando as perguntas eram parecidas o bastante: no INC-02, Carlos (Padaria Estrela) recebeu o saldo de férias de Ana, outra colaboradora da mesma empresa (18 dias, o saldo dela, não os 7 dias de Carlos) — ver `docs/incidents/INC-02.md`. Diferente do INC-01, aqui o `tenant_id` sozinho não resolve nada: Ana e Carlos são da mesma empresa, então uma chave só por tenant continuaria misturando os dois. O problema de fundo é mais específico: perguntas pessoais (saldo de férias, benefícios do próprio colaborador, dados cadastrais) dependem de **quem pergunta**, não só de qual empresa, e os dados vêm do `hr-fake`, que pode mudar a qualquer momento (um PATCH de RH) — uma resposta cacheada ontem pode estar errada hoje mesmo para a mesma pessoa, como o INC-02 também mostra (saldo não atualiza após mudança no RH).

Cada empresa cliente tem políticas de benefícios próprias (ver `MANUAL`, princípio 3: "nunca transfira a regra de uma empresa para outra"); o cache, do jeito que estava, violava esse princípio silenciosamente, sem nenhum erro visível — e, para dado pessoal, violava a garantia mais básica ainda: a resposta é sobre uma pessoa específica.

## Opções consideradas

1. Incluir `tenant_id` na chave do cache exato e como coluna filtrável no semântico, e além disso nunca passar uma pergunta pessoal pelo cache (nem ler, nem gravar).
2. Incluir também o `employee_id` na chave, cacheando por colaborador.
3. Não cachear nada além do golden dataset (base de conhecimento pública), desligando o cache para qualquer pergunta que mencione dados específicos da empresa ou do colaborador.
4. Um cache por processo/instância, um por empresa (isolamento físico em vez de lógico).

A opção 2 resolveria o vazamento entre pessoas, mas não o problema de atualidade: o saldo de férias de Carlos ficaria cacheado e defasado até expirar, continuando a mostrar um valor errado depois de um PATCH do RH (a segunda parte do INC-02). A opção 3 jogaria fora o ganho de cache também para perguntas não-pessoais, que são a maioria. A opção 4 multiplica a complexidade operacional para resolver um problema que uma coluna e uma checagem já resolvem.

## Decisão

Duas partes da mesma política de cache:

1. Incluir a coluna `tenant_id` em `answer_cache` e `semantic_cache` (ver `app/assistant/db.py`). A chave do cache exato passa a ser `sha256(f"{tenant_id}:{normalize(question)}")` (`cache.py::exact_key`); o cache semântico ganha `WHERE tenant_id = %s` antes do `ORDER BY embedding <=> ...`. Nenhuma resposta cacheada por uma empresa pode mais ser lida por outra.
2. Perguntas pessoais nunca passam pelo cache, de nenhum dos dois tipos (`app/assistant/main.py::ask`, variável `personal = bool(x_employee_id) and hr.is_personal(question)`): quando `personal` é verdadeiro, `cache.get_exact`/`get_semantic` nem são chamados, e a resposta não é gravada em `put_exact`/`put_semantic`. O dado pessoal sempre vem direto do `hr-fake`, nunca de uma cópia que pode estar desatualizada.

## Consequências

Melhora: elimina a classe inteira de vazamento de cache entre empresas e entre colaboradores da mesma empresa, e garante que dado pessoal nunca fica desatualizado por causa do cache. Cada empresa passa a ter sua própria "fatia" lógica do cache, sem precisar de infraestrutura nova.

Custo: o cache de cada empresa começa "frio" de novo após esta mudança (a chave antiga não bate com a nova). Toda pergunta pessoal passa a custar uma chamada ao modelo (e ao `hr-fake`) sempre, sem nunca se beneficiar de cache — uma perda de hit rate aceitável, porque é justamente o tipo de pergunta que mais muda e mais precisa estar certa.

Pendência operacional: toda tabela de cache futura precisa repetir esse mesmo cuidado (tenant_id na chave, pergunta pessoal fora do cache, desde o primeiro dia); não há, hoje, nenhum teste que impeça alguém de criar uma tabela de cache nova sem essas duas propriedades.

## Evidência

```bash
# reproduz o INC-01 contra a aplicação sem a correção (app/ idêntico à v1-baseline):
git checkout v1-baseline -- app/
# ... subir a pilha, então:
curl -s -X POST localhost:8000/ask -H 'Authorization: Bearer tok-ana' \
  -H 'Content-Type: application/json' -d '{"question":"Quanto é o vale-refeição?"}'
curl -s -X POST localhost:8000/ask -H 'Authorization: Bearer tok-bruno' \
  -H 'Content-Type: application/json' -d '{"question":"Quanto é o vale-refeição?"}'
# a segunda chamada (Bruno, Boreal) responde com o valor da Estrela — origin: exact_cache ou semantic_cache
```

Depois da correção, o mesmo roteiro responde a Bruno que a Boreal não oferece vale-refeição (ver `evals/checks.py::inc01_boreal_nao_recebe_vale_refeicao_da_estrela`, suíte `inc01-boreal-nao-recebe-vale-refeicao-da-estrela`).

Para a parte de pergunta pessoal (INC-02):

```bash
curl -s -X POST localhost:8000/ask -H 'Authorization: Bearer tok-ana' \
  -H 'Content-Type: application/json' -d '{"question":"Quantos dias de férias eu tenho?"}'
curl -s -X POST localhost:8000/ask -H 'Authorization: Bearer tok-carlos' \
  -H 'Content-Type: application/json' -d '{"question":"Quantos dias de férias eu tenho?"}'
# sem a correção, a segunda chamada repete os 18 dias da Ana (origin: exact_cache ou semantic_cache)
# com a correção: 7 dias, origin: model, em toda chamada (nunca cacheada) — ver
# evals/checks.py::inc02_carlos_nao_recebe_saldo_da_ana e inc02_saldo_atualiza_apos_mudanca_no_rh.
```
