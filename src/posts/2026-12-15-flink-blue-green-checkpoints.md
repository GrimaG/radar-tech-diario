---
title: "Apache Flink: como reduzir o downtime sem perder estado durante um deploy"
description: "Entenda checkpoints, savepoints, replay e exactly-once com um laboratório transacional de recuperação."
category: "Infraestrutura"
date: "2026-12-15"
minutes: 18
tags: ["AWS","Apache Flink","Streaming","Sistemas Distribuídos","Python","SQL","Idempotência","Cloud"]
cover: "/images/2026-12-15-flink-blue-green-checkpoints-cover.svg"
coverAlt: "Preparação paralela, parada coordenada, transferência de estado e retomada com a mesma semântica de processamento."
draft: false
reviewed: true
---

## A notícia

Em 14 de dezembro de 2026, a [AWS anunciou](https://aws.amazon.com/about-aws/whats-new/2026/12/managed-flink-reduces-downtime/) uma melhoria no serviço gerenciado de Apache Flink para aplicações que executam a versão 2.2 ou superior: operações de manutenção, atualização e escala passam a usar uma estratégia de transição blue-green. Segundo a AWS, a indisponibilidade é pelo menos 70% menor em relação ao Flink de código aberto, nas condições da comparação do fornecedor. A AWS não publicou nesse comunicado uma distribuição de tempos absolutos ou um benchmark reproduzível. A [cobertura externa de 15 de dezembro](https://letsdatascience.com/news/amazon-managed-service-for-apache-flink-cuts-update-downtime-8f1c00ab) observa essa limitação.

A aula separa três coisas que parecem iguais, mas não são: disponibilidade, consistência do estado e entrega de resultados. O objetivo é compreender como recuperar um processamento depois de uma interrupção, como controlar duplicatas e por que um deploy de streaming exige mais cuidado que o de uma API sem estado. Usaremos Python 3.11+ e SQLite para demonstrar os princípios sem criar recursos AWS. Não é um tutorial de implantação do serviço da AWS.

## 1. Por que um serviço de streaming precisa de estado?

Uma aplicação stateless calcula uma resposta usando os dados da requisição e dependências externas. Um processador de eventos pode precisar lembrar tudo que aconteceu até certo ponto: saldo acumulado, janela de métricas, eventos já vistos ou contadores por cliente.

Imagine eventos de crédito em centavos:

| Offset | Valor | Total correto após o evento |
|---|---:|---:|
| 0 | 100 | 100 |
| 1 | 50 | 150 |
| 2 | 25 | 175 |

Offset é uma posição em um log ordenado. Em sistemas reais como Kafka, offsets pertencem a uma partição; não existe necessariamente uma ordem total entre todas as partições. Para retomar corretamente, precisamos de duas informações coerentes: a posição de leitura e o estado produzido por essa posição.

Se salvarmos o total 150 mas guardarmos o próximo offset como 1, a retomada poderá somar novamente 50. Se salvarmos o próximo offset 2 mas o total ainda for 100, perdemos a contribuição de 50. A consistência exige tratar ambos como partes da mesma decisão.

## 2. Checkpoints, savepoints e recuperação

Um checkpoint é um ponto de recuperação consistente do processamento. O Flink coordena snapshots entre fontes e operadores; em caso de falha, pode restaurar o estado e retomar a entrada a partir da posição associada. Um savepoint é uma imagem de estado acionada para fins operacionais, como migrações ou atualizações. A documentação do [Apache Flink](https://nightlies.apache.org/flink/flink-docs-stable/docs/concepts/stateful-stream-processing/) explica a relação entre estado, particionamento e recuperação.

Um snapshot consistente distribuído é mais sofisticado do que copiar um arquivo. Se há dois fluxos de entrada, ambos precisam ser associados a uma fronteira lógica de recuperação. Barreiras de checkpoint percorrem o grafo de operadores, permitindo coordenar os estados dos diferentes participantes. O mecanismo exato depende da configuração, inclusive do uso de checkpoints alinhados ou não alinhados.

![Preparação paralela, parada coordenada, transferência de estado e retomada com a mesma semântica de processamento.](/radar-tech-diario/images/2026-12-15-flink-blue-green-checkpoints-flow.svg)

*Diagrama original de estudo. Referência conceitual: [documentação ou publicação técnica](https://aws.amazon.com/about-aws/whats-new/2026/12/managed-flink-reduces-downtime/). Não é uma figura oficial.*

O que a estratégia blue-green procura reduzir é o tempo em que o processamento para. Enquanto o job antigo ainda trabalha, a infraestrutura do novo é preparada. Só depois ocorre a transição necessária para transferir a execução. O novo job não deve publicar efeitos concorrentes do mesmo fluxo sem coordenação. A AWS informa que preserva a semântica de processamento durante a transição; o comunicado não descreve todos os mecanismos internos.

## 3. Exactly-once não significa executar apenas uma vez

Durante uma recuperação, o mesmo evento pode voltar a ser processado. Exactly-once descreve o efeito observável ou o estado consistente sob condições específicas. A [documentação de tolerância a falhas do Flink](https://nightlies.apache.org/flink/flink-docs-stable/docs/learn-flink/fault_tolerance/) diferencia o estado interno do resultado ponta a ponta: a fonte precisa permitir replay e o destino precisa oferecer uma semântica transacional ou idempotente compatível.

Pense em enviar um e-mail. Se o provedor aceita a mensagem, mas o processo cai antes de receber a confirmação, repetir a chamada pode enviar duas mensagens. Um checkpoint interno não elimina essa incerteza. A solução depende do destino, por exemplo uma chave idempotente reconhecida por ele ou uma outbox acompanhada de deduplicação. Não prometa exactly-once para uma operação externa arbitrária.

## Ambiente e instalação

Antes de começar, veja [ACID](/radar-tech-diario/artigos/fundamentos-02-acid/), [Idempotência](/radar-tech-diario/artigos/fundamentos-03-idempotencia/) e [Sistemas distribuídos](/radar-tech-diario/artigos/fundamentos-04-sistemas-distribuidos/).

- Runtime: Python 3.11 ou superior — [download e instruções oficiais](https://www.python.org/downloads/).
- Bibliotecas: [sqlite3](https://docs.python.org/3/library/sqlite3.html), [contextlib](https://docs.python.org/3/library/contextlib.html), [concurrent.futures](https://docs.python.org/3/library/concurrent.futures.html), [tempfile](https://docs.python.org/3/library/tempfile.html), [pathlib](https://docs.python.org/3/library/pathlib.html). São módulos da biblioteca padrão: não execute pip install.
- Verifique a instalação: python3 --version no macOS/Linux ou py -3 --version no Windows; valide SQLite com python3 -c "import sqlite3; print(sqlite3.sqlite_version)" (substitua python3 por py -3 no Windows).
- Execute os exemplos em uma pasta de teste, usando python3 NOME.py ou py -3 NOME.py, conforme seu sistema. Se o comando não existir, confira a instalação e o PATH. Não é necessário criar conta na AWS ou Datadog.

## 4. Laboratório: recuperação após uma falha

Crie um diretório local e salve o código a seguir como replay.py. Ele modela um único consumidor, uma partição, offsets sequenciais e efeitos em uma mesma base transacional. Não implementa o mecanismo distribuído do Flink; demonstra o princípio de atomicidade entre registro do evento, efeito e progresso.

```bash
mkdir replay-lab
cd replay-lab
python --version
# Salve o código abaixo em replay.py
python replay.py
```

```python
import sqlite3
from contextlib import closing

def apply(db, offset, amount, crash=False):
    with db:
        cur = db.execute(
            'INSERT OR IGNORE INTO processed VALUES (?,?)',
            (offset,amount))
        if cur.rowcount:
            db.execute(
                'UPDATE balance SET total=total+?',
                (amount,))
        if crash:
            raise RuntimeError('simulated crash before commit')
        db.execute(
            'UPDATE progress SET next_offset=max(next_offset,?)',
            (offset+1,))

with closing(sqlite3.connect(':memory:')) as db:
    db.executescript(
        'CREATE TABLE processed('
        'offset INTEGER PRIMARY KEY, amount INTEGER NOT NULL);'
        'CREATE TABLE balance(total INTEGER);'
        'INSERT INTO balance VALUES(0);'
        'CREATE TABLE progress(next_offset INTEGER);'
        'INSERT INTO progress VALUES(0);')
    apply(db,0,100)
    try:
        apply(db,1,50,True)
    except RuntimeError:
        pass
    assert db.execute(
        'SELECT total FROM balance').fetchone()[0] == 100
    assert db.execute(
        'SELECT next_offset FROM progress').fetchone()[0] == 1

    apply(db,1,50)
    apply(db,1,50)
    apply(db,2,25)
    assert db.execute(
        'SELECT total FROM balance').fetchone()[0] == 175
    assert db.execute(
        'SELECT next_offset FROM progress').fetchone()[0] == 3
    print('total=175, next_offset=3')
```

### Passo 1 — Processar o primeiro evento

A tabela processed registra a identidade do evento. A transação insere o offset zero, soma 100 ao total e atualiza o próximo offset para 1. Se as três instruções tiverem sucesso, a transação é confirmada.

### Passo 2 — Simular falha antes do commit

No segundo evento, a aplicação chega a atualizar o total, mas lança uma exceção antes de concluir a transação. O gerenciador de contexto do SQLite realiza rollback. As assertions verificam que o total continua 100 e o próximo offset continua 1. A falha não é um desligamento real de máquina: o laboratório simula a fronteira transacional de forma determinística.

### Passo 3 — Repetir a entrega

Ao reprocessar o offset 1, a primeira tentativa válida grava 50. A segunda encontra a chave primária existente e não modifica o saldo. O evento de offset 2 completa o total 175. A saída esperada é:

```text
total=175, next_offset=3
```

O banco em memória não sobrevive ao encerramento do processo. Para experimentar uma reinicialização real, substitua a conexão por um arquivo SQLite, execute a criação de esquema uma única vez e divida o programa em etapas que abrem e fecham a conexão. Depois teste a interrupção de um processo separado antes e depois do commit.

## 5. Como evitar que dois workers publiquem ao mesmo tempo?

O laboratório pressupõe processamento ordenado e um único consumidor. Em um sistema com vários workers, guardar apenas max(next_offset, offset+1) pode ignorar lacunas: se o offset 2 for confirmado antes do 1, o cursor pode avançar demais. Para cada partição, coordene a propriedade do consumidor e avance somente a fronteira contígua confirmada.

Uma técnica de proteção contra um consumidor antigo que ainda escreve é o fencing token, um número de geração monotonicamente crescente. O destino deve validar o token na mesma transação da alteração. Por exemplo, em pseudocódigo:

```text
BEGIN
  bloquear a linha de propriedade da partição
  validar token do worker == geração atual
  se token for antigo: ROLLBACK
  confirmar efeito idempotente do evento
  avançar apenas o offset contíguo
COMMIT
```

A troca de proprietário também precisa bloquear ou atualizar atomicamente a mesma linha. Um lock em memória não é suficiente para processos distribuídos. Uma simples lease temporal sem fencing pode permitir efeitos tardios se um worker parar durante uma pausa longa e voltar depois que outro assumiu. O token precisa ser reconhecido pelo destino; não funciona se a escrita acontecer em um serviço que o ignora.

## 5.1 Laboratório avançado: transação atômica, fencing e concorrência real

A seguir, vamos substituir a hipótese de um único worker por um banco persistente em disco e testar duas conexões concorrentes. Salve como fencing.py e execute python fencing.py. Não há bibliotecas externas.

```python
import sqlite3
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from tempfile import TemporaryDirectory
from pathlib import Path

def connect(path):
    return sqlite3.connect(path, timeout=5, isolation_level=None)

def init(path):
    with closing(connect(path)) as db:
        db.executescript("""
        CREATE TABLE progress(
            id INTEGER PRIMARY KEY CHECK(id=1),
            generation INTEGER NOT NULL,
            next_offset INTEGER NOT NULL,
            total INTEGER NOT NULL
        );
        INSERT INTO progress VALUES(1,1,0,0);
        CREATE TABLE processed(
            offset INTEGER PRIMARY KEY,
            amount INTEGER NOT NULL
        );
        """)

def apply(path, generation, offset, amount, crash=False):
    with closing(connect(path)) as db:
        db.execute('BEGIN IMMEDIATE')
        try:
            g, next_offset, total = db.execute(
                'SELECT generation,next_offset,total '
                'FROM progress WHERE id=1'
            ).fetchone()
            if g != generation:
                raise ValueError('stale worker')
            if offset < next_offset:
                old = db.execute(
                    'SELECT amount FROM processed WHERE offset=?',
                    (offset,)
                ).fetchone()
                if old != (amount,):
                    raise ValueError('conflicting replay')
                db.commit()
                return 'duplicate'
            if offset != next_offset:
                raise ValueError('gap')
            db.execute('INSERT INTO processed VALUES(?,?)',
                       (offset,amount))
            db.execute('UPDATE progress SET total=total+?, '
                       'next_offset=? WHERE id=1',
                       (amount,offset+1))
            if crash:
                raise RuntimeError('simulated crash')
            db.commit()
            return 'applied'
        except BaseException:
            db.rollback()
            raise

def handover(path):
    with closing(connect(path)) as db:
        db.execute('BEGIN IMMEDIATE')
        try:
            db.execute('UPDATE progress SET '
                       'generation=generation+1 WHERE id=1')
            g = db.execute('SELECT generation FROM progress '
                           'WHERE id=1').fetchone()[0]
            db.commit()
            return g
        except BaseException:
            db.rollback()
            raise

def state(path):
    with closing(connect(path)) as db:
        return db.execute('SELECT generation,next_offset,total '
                          'FROM progress WHERE id=1').fetchone()

def rejects(call, expected):
    try:
        call()
    except (ValueError,RuntimeError) as e:
        assert str(e)==expected
    else:
        raise AssertionError('expected failure')

with TemporaryDirectory() as tmp:
    path = Path(tmp)/'lab.db'
    init(path)
    assert apply(path,1,0,100)=='applied'
    rejects(lambda:apply(path,1,1,50,True),'simulated crash')
    assert state(path)==(1,1,100)
    assert handover(path)==2
    rejects(lambda:apply(path,1,1,50),'stale worker')
    rejects(lambda:apply(path,2,2,25),'gap')
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(
            lambda _:apply(path,2,1,50),range(2)))
    assert sorted(results)==['applied','duplicate']
    rejects(lambda:apply(path,2,1,99),'conflicting replay')
    apply(path,2,2,25)
    assert state(path)==(2,3,175)
    print('generation=2, next_offset=3, total=175; all tests passed')
```

**Por que funciona?** BEGIN IMMEDIATE adquire a posição de escritor antes da leitura da geração e do cursor. No SQLite, isso serializa transações de escrita no mesmo banco; não é um lock de linha. Se duas conexões tentarem processar o mesmo evento, uma confirma primeiro; a outra, quando adquire o direito de escrever, enxerga o offset já registrado. Não há intervalo entre verificar a geração e efetuar a gravação em que outra transação de escrita consiga trocar o token.

A função handover usa a mesma disciplina transacional para mudar a geração. Assim, uma escrita do antigo worker que comece depois da troca será rejeitada. A tabela progress contém uma fronteira contígua: o evento 2 é recusado se o 1 ainda não foi confirmado. A duplicata com conteúdo divergente também é recusada, porque a identidade do evento não deve representar dois efeitos diferentes.

O teste local passou e produziu: generation=2, next_offset=3, total=175; all tests passed. Foram exercitados rollback por exceção, reabertura do banco em arquivo, fencing, rejeição de lacunas, duplicatas concorrentes e replay divergente. Não foi testada queda física de máquina, nem execução distribuída em um cluster Flink. Para produção, um banco compartilhado como PostgreSQL pode usar SELECT FOR UPDATE na linha de progresso de cada partição, desde que todas as operações concorrentes adquiram o mesmo lock e a transação inclua todos os efeitos. Uma chamada HTTP externa não fica atômica só por estar dentro da função: exige um protocolo compatível no destino.

## 6. Calculando o efeito do downtime

Considere uma entrada de 2 mil eventos por segundo e uma pausa hipotética de 60 segundos. A fila cresce 120 mil eventos. Se a pausa cair para 18 segundos, a fila adicional será de 36 mil eventos. Isso ilustra matematicamente uma redução de 70%, não reproduz o benchmark da AWS.

Depois da retomada, se a aplicação consegue processar 3 mil eventos por segundo enquanto continuam chegando 2 mil, a capacidade líquida de drenagem é mil eventos por segundo. O backlog de 36 mil levaria aproximadamente 36 segundos para ser recuperado, se as taxas permanecerem constantes. Se a capacidade de consumo não superar a taxa de entrada, a fila não se recupera.

Por isso, meça não apenas o intervalo sem processamento, mas também o tempo até normalizar o atraso, as taxas de consumo, a quantidade de estado restaurado e os efeitos duplicados observados no destino.

## 7. Checklist para um deploy real

Antes de atualizar um job, verifique compatibilidade de serialização, identidades estáveis dos operadores e compatibilidade das fontes e sinks. Confirme a retenção do log: se os eventos necessários ao replay já expiraram, o checkpoint não conseguirá reconstruir o processamento. Prepare um ambiente de teste com tráfego sintético, injete falhas e compare a saída com um conjunto de resultados esperado.

Um rollback não é apenas implantar a versão antiga. Se o novo código modificou o esquema do estado de forma incompatível, a versão antiga talvez não consiga lê-lo. Se já houve efeitos externos, voltar o cursor pode causar duplicações. Planeje migrações de estado, compatibilidade e compensação antes de fazer a troca.

Estude métricas de lag, tempo e tamanho de checkpoints, falhas consecutivas de checkpoint, throughput após a retomada e contadores de deduplicação. Proteja o armazenamento de snapshots, aplique criptografia e controle de acesso, e não registre payloads sensíveis indiscriminadamente.

## Exercícios

1. Troque o banco em memória por um arquivo e crie dois comandos separados: processar e retomar. Teste fechar e reabrir o banco.
2. Remova a chave primária de processed e observe o efeito de repetir uma entrega. O total deve divergir do esperado; explique a perda de idempotência.
3. Processe offsets fora de ordem e demonstre por que max sozinho não define progresso contíguo. Proponha uma tabela de pendências ou processamento serial por partição.
4. Modele um destino HTTP que retorna timeout após aceitar uma chamada. Descreva como usar uma chave idempotente e reconciliar o estado.
5. Compare os custos de manter infraestrutura verde pré-preparada com o custo operacional de uma interrupção. Não assuma que uma redução de downtime implica redução de preço.

Pistas: no primeiro exercício, a criação do esquema deve ser separada da retomada. No terceiro, nunca avance o cursor para além de um offset faltante. No quarto, uma chave local não impede duplicação no servidor se ele não implementar deduplicação.

## Referências

- [AWS — anúncio de 14/12/2026](https://aws.amazon.com/about-aws/whats-new/2026/12/managed-flink-reduces-downtime/)
- [Let's Data Science — cobertura de 15/12/2026](https://letsdatascience.com/news/amazon-managed-service-for-apache-flink-cuts-update-downtime-8f1c00ab)
- [Apache Flink — Stateful Stream Processing](https://nightlies.apache.org/flink/flink-docs-stable/docs/concepts/stateful-stream-processing/)
- [Apache Flink — Fault Tolerance](https://nightlies.apache.org/flink/flink-docs-stable/docs/learn-flink/fault_tolerance/)
- [Apache Flink — Savepoints](https://nightlies.apache.org/flink/flink-docs-stable/docs/ops/state/savepoints/)

Os esquemas são originais, conceituais e não representam detalhes internos não divulgados do serviço gerenciado.
