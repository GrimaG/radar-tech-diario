---
title: "FinOps para agentes de IA: como medir custo por execução com Bedrock e AgentCore"
description: "Aprenda a controlar custos de agentes autônomos, correlacionar spans, limitar ferramentas e medir resultados reais."
category: "Inteligência Artificial"
date: "2026-12-15"
minutes: 17
tags: [AWS, Bedrock, AgentCore, FinOps, observabilidade, agentes, atomicidade, Python, SQLite, idempotência]
cover: "/images/finops-cover.svg"
coverAlt: "Agente de IA, telemetria, orçamento e custo por resultado"
draft: false
---

## O que aconteceu

Em 14 de dezembro de 2026, a AWS publicou uma análise dos lançamentos do re:Invent relacionados à execução de agentes de IA. O artigo conecta recursos de controle de inferência, observabilidade de custo e governança de agentes. Os anúncios originais ocorreram no início de dezembro; a novidade dentro da janela de estudo é o resumo técnico publicado no dia 14, e não um lançamento integralmente novo.

A análise da Forrester, de 10 de dezembro, destaca o avanço na atribuição de custos por etapa e ressalta uma distinção importante: saber quanto um agente custa não demonstra que ele cria valor. Alguns recursos, incluindo Bedrock Gateway, smart routing e visibilidade granular de custos do AgentCore, ainda estavam em modalidades de prévia no material consultado. Não os trate como disponíveis para qualquer conta ou região.

## Por que agentes são diferentes de APIs tradicionais

Em uma API convencional, geralmente conhecemos a sequência de operações a partir do código. Uma chamada pode consultar um banco, aplicar regras e responder. Embora os tempos variem, o conjunto de dependências é relativamente previsível.

Um agente baseado em um modelo de linguagem pode decidir em tempo de execução quais ferramentas usar, quantas chamadas realizar e se precisa tentar novamente. Essa flexibilidade é útil para tarefas abertas, mas introduz variabilidade de custo, duração e efeitos colaterais.

Imagine um agente que investiga alertas de produção. Uma execução simples consulta métricas e prepara um relatório. Outra precisa buscar logs, examinar o histórico de deploy, ler documentação e verificar hipóteses. O segundo caso pode consumir muito mais tokens e recursos sem necessariamente produzir uma conclusão melhor.

FinOps é uma prática de gestão colaborativa do valor e dos gastos de tecnologia. Aplicada à IA, exige combinar telemetria técnica, atribuição financeira e resultados verificáveis.

## Anatomia de uma execução

Uma organização pode modelar a execução de um agente como uma árvore de spans, seguindo os conceitos de tracing distribuído. Cada span representa uma operação com início, fim, contexto e estado.

```text
trace: investigar-alerta
  span: planejar
    chamada de modelo
  span: consultar-metricas
    chamada de ferramenta
  span: verificar-hipotese
    chamada de modelo
  span: gerar-relatorio
    chamada de modelo
  span: validar
    teste de resultado
```

Ao registrar o identificador do agente, da sessão, do modelo e do proprietário, torna-se possível agrupar métricas por produto e por tipo de tarefa. Evite colocar identificadores de usuários ou sessões individuais como dimensões de todas as séries temporais: cardinalidade excessiva aumenta custos e dificulta a agregação. Traces são mais apropriados para detalhamento individual.

Conforme a AWS, a visibilidade de custo do AgentCore em prévia inclui estimativas de despesas por execução e operação, e o Agent Registry agrega informações de frotas. O Bedrock Gateway, também em prévia restrita, é apresentado como um ponto de controle de acesso a modelos e de limites financeiros. A cobrança efetiva deve ser reconciliada com registros financeiros, não inferida exclusivamente das estimativas em tempo real.

## Custo unitário e valor entregue

Considere preços inteiramente hipotéticos, não uma tabela oficial da AWS:

- Inferência: US$ 0,12 por execução média.
- Ferramentas e computação: US$ 0,03.
- Avaliação do resultado: US$ 0,02.

O custo médio total seria US$ 0,17. Com mil execuções, seriam US$ 170. Se somente 800 tarefas produzirem um resultado aceito, o custo por tarefa bem-sucedida seria US$ 0,2125.

Esse indicador é mais útil que custo médio por chamada quando o objetivo é resolver problemas. Um sistema muito barato que falha frequentemente pode custar mais por resultado útil.

Também calcule percentis: uma média baixa pode esconder uma cauda de execuções extremamente caras. Defina limites máximos por tarefa, monitore p95 de duração e avalie a qualidade em diferentes categorias de solicitação.

## Exemplo didático em Python: orçamento por sessão

O exemplo abaixo usa unidades fictícias de custo em milésimos de dólar. Não chama serviços externos e não representa uma API da AWS.

```python
from dataclasses import dataclass

@dataclass
class Budget:
    limit: int
    spent: int = 0

    def reserve(self, maximum: int) -> None:
        if maximum < 0 or self.spent + maximum > self.limit:
            raise RuntimeError("Orçamento excedido")
        self.spent += maximum

    def settle(self, reserved: int, actual: int) -> None:
        if not 0 <= actual <= reserved:
            raise ValueError("Custo fora da reserva")
        self.spent -= reserved - actual

budget = Budget(limit=200)
budget.reserve(80)
budget.settle(reserved=80, actual=55)
budget.reserve(100)
budget.settle(reserved=100, actual=90)
print(budget.spent)  # 145 milésimos
```

Em produção, a reserva precisa ser atômica para impedir que chamadas concorrentes excedam o limite. Preveja custos de entrada, saída, ferramentas e retries; use limites de tokens e de etapas. Se uma operação já foi enviada a um provedor, um cancelamento local não garante a ausência de cobrança. Reconcile posteriormente o valor real.

## Laboratório: construindo uma reserva realmente atômica

### Passo 1 — Entenda a condição de corrida

Suponha saldo de 100 e dois workers que desejam reservar 80 cada. Ambos leem 100 antes de qualquer escrita. Se ambos aprovarem a chamada e sobrescreverem o saldo com 20, o banco aparenta ter saldo positivo, embora 160 já tenham sido comprometidos. Esse erro é uma atualização perdida. Uma simples checagem em Python não protege processos diferentes.

![Diagrama comparando a condição de corrida com uma transação serializada](/radar-tech-diario/images/finops-atomicidade.svg)

### Passo 2 — Defina o contrato e as invariantes

Use inteiros em milésimos de dólar. Para cada operação, gere uma chave estável antes da reserva. O saldo disponível mais as reservas ainda abertas mais os valores liquidados deve ser igual ao orçamento inicial. Nenhuma reserva pode tornar o saldo negativo. Uma repetição da mesma chave não deve descontar ou devolver dinheiro duas vezes. A chamada externa ocorre **depois** do commit; a reserva por si só não garante exatamente uma chamada externa.

### Passo 3 — Implemente e execute

Pré-requisito: Python 3.11 ou 3.12, sem dependências adicionais. Crie um arquivo `budget.py` e cole o código abaixo. Execute `python budget.py`. O laboratório usa SQLite local, que serializa escritores com `BEGIN IMMEDIATE`, e cada worker abre sua própria conexão.

```python
import sqlite3
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from tempfile import TemporaryDirectory
from pathlib import Path


def reserve(path, op, maximum):
    if maximum <= 0:
        raise ValueError('maximum deve ser positivo')
    with closing(sqlite3.connect(path, timeout=10)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        old = db.execute('SELECT maximum FROM reservations WHERE id=?', (op,)).fetchone()
        if old is not None:
            if old[0] != maximum:
                raise ValueError('chave reutilizada com outro valor')
            return 'existing'
        changed = db.execute('UPDATE budget SET available=available-? WHERE id=1 AND available>=?', (maximum, maximum)).rowcount
        if changed != 1:
            return 'denied'
        db.execute('INSERT INTO reservations VALUES (?, ?, NULL)', (op, maximum))
        return 'reserved'


def settle(path, op, actual):
    with closing(sqlite3.connect(path, timeout=10)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT maximum, actual FROM reservations WHERE id=?', (op,)).fetchone()
        if row is None:
            raise KeyError(op)
        maximum, previous = row
        if not 0 <= actual <= maximum:
            raise ValueError('custo fora da reserva')
        if previous is not None:
            if previous != actual:
                raise ValueError('liquidação divergente')
            return 'existing'
        db.execute('UPDATE reservations SET actual=? WHERE id=?', (actual, op))
        db.execute('UPDATE budget SET available=available+? WHERE id=1', (maximum-actual,))
        return 'settled'


with TemporaryDirectory() as tmp:
    path = str(Path(tmp) / 'budget.db')
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript('''CREATE TABLE budget(id INTEGER PRIMARY KEY, available INTEGER NOT NULL CHECK(available>=0));
        INSERT INTO budget VALUES(1, 200);
        CREATE TABLE reservations(id TEXT PRIMARY KEY, maximum INTEGER NOT NULL CHECK(maximum>0), actual INTEGER CHECK(actual BETWEEN 0 AND maximum));''')
    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(lambda i: reserve(path, f'op-{i}', 80), range(10)))
    assert results.count('reserved') == 2
    assert results.count('denied') == 8
    winner = f'op-{results.index("reserved")}'
    assert reserve(path, winner, 80) == 'existing'
    assert settle(path, winner, 55) == 'settled'
    assert settle(path, winner, 55) == 'existing'
    with closing(sqlite3.connect(path)) as db:
        assert db.execute('SELECT available FROM budget WHERE id=1').fetchone()[0] == 65
    print('2 reservas, 8 recusas, saldo final 65; retries idempotentes')
```

Saída obtida no teste local:

```text
2 reservas, 8 recusas, saldo final 65; retries idempotentes
```

### Passo 4 — Entenda por que funciona

1. `BEGIN IMMEDIATE` adquire a transação de escrita antes da leitura da reserva existente. Outro escritor precisa aguardar ou recebe erro de ocupação.
2. O UPDATE condicional testa e desconta o saldo no próprio banco. Se nenhuma linha for alterada, a reserva é recusada.
3. O INSERT registra a chave única dentro da mesma transação. Se falhar, o gerenciador de contexto desfaz a alteração do saldo. Ao sair normalmente, confirma a transação.
4. A liquidação registra o custo real e devolve apenas a diferença. Uma repetição com o mesmo valor não devolve dinheiro novamente. Uma repetição divergente é erro.
5. Dez workers disputam 200 unidades: só dois conseguem reservar 80. Sobram 40. Liquidar uma reserva de 80 com custo 55 devolve 25, resultando em 65.

### Passo 5 — Leve o desenho para produção

Em vários pods, um lock Python protege apenas um processo. SQLite neste laboratório usa um único arquivo local; não é a recomendação para um cluster distribuído. Em PostgreSQL, use uma transação por operação, um UPDATE condicional na linha de orçamento e uma tabela de reservas com chave única. Coordene a verificação da chave e a escrita com bloqueio de linha (SELECT FOR UPDATE) ou inserção idempotente; em conflitos, faça rollback e releia o registro. Não mantenha transações abertas durante uma chamada ao modelo.

Se o worker cair depois da reserva e antes de chamar o provedor, a reserva fica pendente. Se cair depois de enviar a chamada, o custo pode ser desconhecido. Mantenha estados RESERVED, SUBMITTED e SETTLED, com identificador de operação do provedor quando existir. Use reconciliação periódica e não libere automaticamente valores de uma chamada cujo resultado é desconhecido. A idempotência do banco não implica idempotência do provedor.

Se o custo real ultrapassar o limite estimado, registre e reconcilie o excedente como incidente financeiro; este laboratório rejeita essa situação deliberadamente. Em produção, aplique limites de tokens e ferramentas e uma política explícita de sobrecusto. Trate timeouts de lock como falhas transitórias com retries limitados e jitter, sempre usando a mesma chave.

### Passo 6 — Amplie os testes

Repita o teste com saldo 79 e uma reserva de 80 (deve recusar); provoque uma exceção entre o UPDATE e o INSERT e verifique rollback; tente liquidar a mesma operação com valores diferentes; simule queda antes e depois da chamada externa. Os testes adicionais são exercícios propostos, não resultados executados.

Fontes técnicas do laboratório: [transações SQLite](https://www.sqlite.org/lang_transaction.html), [isolamento SQLite](https://www.sqlite.org/isolation.html) e [sqlite3 no Python](https://docs.python.org/3.12/library/sqlite3.html).

## Governança além de custos

Um agente pode ler informações e alterar sistemas. Limitar seu orçamento não impede uma ação indevida. É necessário separar a política financeira da autorização de ferramentas.

Uma implementação defensiva aplica identidade própria ao agente, permissões mínimas por ferramenta, limites de tempo, allowlists de destinos e aprovação humana para operações sensíveis. O conteúdo retornado por páginas e ferramentas deve ser considerado dado não confiável, não uma nova instrução com autoridade sobre o agente.

A auditoria deve registrar qual ação foi solicitada, autorizada e executada, sem expor segredos ou conteúdo desnecessário. Para tarefas com efeitos externos, como enviar mensagens ou criar registros, utilize chaves de idempotência e valide os resultados antes de declarar sucesso.

## Exercício de estudo

Implemente um simulador com dois modelos fictícios: um barato e outro caro. Crie 30 tarefas com níveis variados de dificuldade. Compare três estratégias: usar sempre o caro, sempre o barato ou escolher com base em um classificador simples.

Defina previamente uma métrica objetiva de aceitação. Registre custo por tentativa, custo por resultado aprovado, latência e taxa de sucesso. Introduza falhas simuladas e limite os retries. O objetivo é encontrar o melhor equilíbrio, não assumir que roteamento inteligente sempre economiza dinheiro.

## Para aprofundar

Estude OpenTelemetry, tracing distribuído, controle de concorrência, IAM, idempotência, avaliação de LLMs, FinOps e mecanismos de orçamento com consistência transacional. Antes de adotar um serviço gerenciado, compare suas necessidades de governança, portabilidade e custos com alternativas de código aberto.

## Fontes

- [AWS: resumo técnico publicado em 14 de dezembro de 2026](https://aws.amazon.com/blogs/machine-learning/reinvent-2026-recap-control-ai-costs-and-govern-agent-fleets-with-amazon-bedrock-agentcore-and-strands/)
- [Forrester: análise independente de custos, 10 de dezembro de 2026](https://www.forrester.com/blogs/aws-reinvent-2026-taming-the-cost-of-agentic-ai/)
- [OpenTelemetry: conceitos de traces](https://opentelemetry.io/docs/concepts/signals/traces/)

Os valores e o exemplo Python são ilustrativos; valide disponibilidade e preços antes de implementar serviços.
