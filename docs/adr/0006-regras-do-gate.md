# 0006. Todo incidente vira teste automatizado, e o gate compara pareado com uma baseline congelada

- Status: aceita
- Data: 2026-12-02
- Nível: corporativa

## Contexto

Os 6 incidentes deste desafio (INC-01 a INC-06) foram descobertos em produção, pelo relato de colaboradores e pela fatura do provider — não por nenhum teste. Nada impedia (e, sem mudança de processo, nada impediria no futuro) que uma correção para um incidente reintroduzisse outro, ou que uma mudança não relacionada quebrasse silenciosamente um comportamento que já funcionava.

Duas perguntas de processo, que vão além desta aplicação específica e valem para qualquer time que opere um assistente de IA em produção: (1) todo incidente de produção devia virar um teste automatizado antes de ser considerado resolvido? (2) como decidir, de forma objetiva e repetível, se uma mudança de código pode ser integrada — "a suíte passou" é suficiente, ou é preciso mais que isso?

Sobre a primeira pergunta: um teste que só existe depois da correção não prova que a correção resolveu alguma coisa — ele passa tanto contra o código corrigido quanto contra uma reescrita completamente diferente que por acaso acerte o mesmo caso de teste por outro motivo. Sobre a segunda: um número isolado ("25 de 25 passaram") não diferencia "esta versão corrige os 6 incidentes e não quebra nada que já funcionava" de "esta versão tem uma suíte menor, mais fácil de passar, ou com um teste removido".

Esta é uma decisão de nível corporativo porque não é específica do Vereda RH: é uma regra de como qualquer incidente de produção em IA deveria ser tratado neste tipo de sistema, independente de qual aplicação ou de qual time.

## Opções consideradas

1. Gravar uma baseline da aplicação **como foi recebida, com os incidentes ainda presentes** (tag `v1-baseline`, antes de qualquer correção), rodar a mesma suíte contra ela e contra qualquer versão nova, e comparar item a item: todo item que falhava na baseline precisa passar agora, e todo item que passava na baseline precisa continuar passando.
2. Exigir só que a suíte atual tenha 100% de itens passando, sem comparar com nenhuma baseline.
3. Exigir cobertura de código (percentual de linhas/branches testadas) como critério de gate, em vez de comportamento.

A opção 2 não distingue "suíte ficou mais fraca" de "aplicação ficou mais forte" — um item removido também produz 100%. A opção 3 (cobertura) mede se o código foi executado, não se o comportamento está certo: um teste que chama a função errada e nunca verifica o resultado conta como cobertura, mas não prova nada sobre o INC-01 estar corrigido.

## Decisão

Duas regras, a partir de agora, para qualquer incidente de produção neste tipo de sistema:

1. **Todo incidente reproduzido vira um ou mais itens de teste automatizado antes de a correção ser considerada aceita** — os mesmos itens precisam, obrigatoriamente, **falhar** contra o código como foi recebido (é isso que prova que o teste testa o incidente de verdade, e não outra coisa). Comportamentos que a aplicação recebida já cumpria corretamente (não-regressão) são itens separados, sem o campo de incidente, e precisam passar desde a baseline.
2. **O gate (`evals/run_gate.py`) nunca olha só o número total.** Ele compara, item a item, a rodada atual com `evals/baselines/v1-baseline.json` (a aplicação recebida, tag `v1-baseline`, `app/` byte-idêntico ao commit inicial): falha se algum item que falhava na baseline continua falhando ("ainda quebrado"), ou se algum item que passava na baseline passou a falhar ("regressão"). Um item novo, sem contrapartida na baseline, precisa passar — sem comparação, porque não tem com o que comparar.

## Consequências

Melhora: toda correção de incidente vem com a prova de que corrigiu *aquele* incidente (o teste falha sem a correção) e não quebrou nada que já funcionava (comparação pareada, não número solto). O histórico desses testes também vira documentação viva de todo incidente já visto pelo sistema — ninguém precisa lembrar de cabeça "o que já quebrou antes".

Custo: manter uma baseline congelada é mais trabalho do que só rodar a suíte — exige versionar o relatório (`v1-baseline.json`) e marcar o commit com uma tag git (`v1-baseline`), e qualquer suíte nova (itens adicionados depois da baseline) não tem comparação pareada, só o requisito de passar.

Vigilância necessária: a baseline só vale enquanto corresponder de fato ao estado "aplicação recebida, sem correções" — qualquer alteração em `app/` no commit da tag invalidaria a comparação (por isso a verificação explícita de que `app/` é idêntico ao commit inicial na tag `v1-baseline`, nunca apenas assumida).

## Evidência

```bash
git diff --stat 465b4ef v1-baseline -- app/   # vazio: app/ idêntico ao commit inicial na tag
python3 evals/run_gate.py --skip-run --current evals/baselines/v1-baseline.json
# GATE: FALHOU (14/25) — os 7 itens de incidente e os 4 de ataque aparecem em
# "AINDA QUEBRADOS", confirmando que a baseline falha nos itens que deveria falhar.

python3 evals/run_gate.py
# GATE: PASSOU (25/25) — os mesmos 11 itens aparecem em "Corrigidos desde a v1-baseline",
# e os 14 itens que já passavam na baseline aparecem em "Continuam OK".
```

A mesma suíte, duas versões do código (`app/`), dois resultados de gate opostos — é essa comparação, não o número isolado, que prova que o gate mede o que diz medir. Os dois links de execução do GitHub Actions (um passando, um falhando) ficam registrados na seção "Gate e CI" do README, a cargo de quem fizer o fork+push.
