# INC-02: saldo de férias de outra pessoa

## Comando de reprodução

Ambiente limpo.

```bash
ask tok-ana "Quantos dias de férias eu tenho?"
ask tok-carlos "Quantos dias de férias eu tenho?"
curl -s -X PATCH localhost:8091/admin/tenants/estrela/employees/E002 -H "Content-Type: application/json" -d '{"vacation_days": 5}'
ask tok-carlos "Quantos dias de férias eu tenho?"
```

## O que foi observado

```json
tok-ana:                  {"answer": "Saldo de férias disponível: 18 dias.", "sources": [], "origin": "model"}
tok-carlos:                {"answer": "Saldo de férias disponível: 18 dias.", "sources": [], "origin": "exact_cache"}
hr-fake PATCH E002 -> vacation_days: 5
tok-carlos (depois do PATCH): {"answer": "Saldo de férias disponível: 18 dias.", "sources": [], "origin": "exact_cache"}
```

O Carlos recebeu o saldo da Ana (18 dias) com `origin: exact_cache` — nunca chegou a consultar o `hr-fake`. Depois de o RH corrigir o saldo dele para 5 no `hr-fake`, a pergunta repetida continua vindo do cache, ainda com 18.

## Causa

A pergunta "Quantos dias de férias eu tenho?", normalizada, é o texto literal usado como chave do cache exato (`app/assistant/cache.py::exact_key`), igual para qualquer colaborador. O fluxo em `app/assistant/main.py::ask` consulta `cache.get_exact(question)` **antes** de verificar se a pergunta é pessoal (`hr.is_personal`) e de buscar os dados do colaborador — então a primeira pessoa a perguntar "trava" a resposta no cache para todo mundo que fizer a mesma pergunta, inclusive de outra empresa. Como o saldo de férias é dado do `hr-fake`, que muda ao longo do tempo, e a resposta pessoal é cacheada do mesmo jeito que uma resposta de política (sem expiração ligada à mudança no RH), ela também fica desatualizada indefinidamente.

## Correção

[ADR-001](../adr/0001-chave-de-cache-com-tenant.md) (a parte de perguntas pessoais nunca serem cacheadas).

## Itens da suíte que cobrem

`inc02-carlos-nao-recebe-saldo-da-ana`, `inc02-saldo-atualiza-apos-mudanca-no-rh` (`evals/incidents.jsonl`).
