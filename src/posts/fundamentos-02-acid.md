---
title: "ACID: transações, isolamento e durabilidade na prática"
description: "Aprenda a construir uma transferência atômica, provocar rollback e entender os níveis de isolamento."
category: "Fundamentos"
date: "2026-12-15"
minutes: 6
tags: ["ACID","SQL","SQLite","PostgreSQL","Atomicidade","Concorrência","Bancos de Dados"]
cover: "/images/fundamentos-02-acid-cover.svg"
coverAlt: "Transferência de 100, com commit, rollback e os quatro princípios ACID."
foundationOrder: 2
draft: false
reviewed: true
---

## O problema

Em uma transferência bancária, debitar uma conta sem creditar a outra é uma falha grave. Executar duas instruções SQL separadas em autocommit não garante que ambas terão sucesso juntas. Precisamos definir uma fronteira transacional.

## 1. As quatro propriedades

**Atomicidade:** todas as alterações da transação são confirmadas ou nenhuma é. Não é sinônimo de isolamento.

**Consistência:** uma transação correta transforma um estado válido em outro válido, respeitando restrições e invariantes. O banco pode aplicar CHECK, UNIQUE e chaves estrangeiras, mas não conhece automaticamente todas as regras de negócio.

**Isolamento:** define como transações concorrentes observam e interferem umas nas outras. O nível escolhido determina quais anomalias são possíveis e quais operações podem precisar de retry.

**Durabilidade:** após confirmação, as alterações devem sobreviver às falhas cobertas pela configuração do banco. Isso depende também de armazenamento, política de sincronização e tipo de falha; não é uma promessa contra perda de todo o datacenter.

![Transferência de 100, com commit, rollback e os quatro princípios ACID.](/radar-tech-diario/images/fundamentos-02-acid-flow.svg)

*Diagrama original de estudo. Referência conceitual: [documentação ou publicação técnica](https://www.sqlite.org/atomiccommit.html). Não é uma figura oficial.*

## 2. Ambiente e instalação

Instale [Python 3.11+](https://www.python.org/downloads/). Usaremos [sqlite3](https://docs.python.org/3/library/sqlite3.html), pathlib e tempfile, todos módulos padrão; não há pip. Para explorar um banco cliente-servidor posteriormente, instale [PostgreSQL](https://www.postgresql.org/download/). PostgreSQL não é necessário para o laboratório.

```bash
mkdir acid-lab
cd acid-lab
python3 --version
# Salve o código em lab.py
python3 lab.py
```

No Windows substitua python3 por py -3, conforme sua instalação.

## 3. Laboratório: transferência de saldo

```python
import sqlite3
from contextlib import closing
from tempfile import TemporaryDirectory
from pathlib import Path

def transfer(path, sender, receiver, cents, crash=False):
    if cents <= 0 or sender == receiver:
        raise ValueError("transferencia invalida")
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            debit = db.execute(
                "UPDATE account SET balance=balance-? "
                "WHERE id=? AND balance>=?",
                (cents, sender, cents))
            if debit.rowcount != 1:
                raise ValueError("saldo insuficiente")
            if crash:
                raise RuntimeError("falha simulada")
            credit = db.execute(
                "UPDATE account SET balance=balance+? WHERE id=?",
                (cents, receiver))
            if credit.rowcount != 1:
                raise ValueError("destino inexistente")
            db.commit()
        except BaseException:
            db.rollback()
            raise

def balances(path):
    with closing(sqlite3.connect(path)) as db:
        return db.execute(
            "SELECT balance FROM account ORDER BY id"
        ).fetchall()

with TemporaryDirectory() as tmp:
    path = Path(tmp)/"bank.db"
    with closing(sqlite3.connect(path)) as db:
        with db:
            db.execute("CREATE TABLE account("
                       "id INTEGER PRIMARY KEY,"
                       "balance INTEGER CHECK(balance>=0) NOT NULL)")
            db.executemany("INSERT INTO account VALUES(?,?)",
                           [(1,1000),(2,500)])
    try:
        transfer(path,1,2,200,crash=True)
    except RuntimeError:
        pass
    assert balances(path)==[(1000,),(500,)]
    transfer(path,1,2,200)
    assert balances(path)==[(800,),(700,)]
    print(balances(path))
```

Saída esperada: [(800,), (700,)]. Os valores são inteiros em centavos para evitar erro de ponto flutuante. O saldo total permanece 1500. A falha simulada ocorre entre débito e crédito, e a consulta posterior confirma que o débito foi revertido. Cada leitura abre nova conexão, demonstrando persistência no arquivo após o fechamento, não uma prova de resistência a perda de energia.

### Por que BEGIN IMMEDIATE?

SQLite admite um escritor por vez no mesmo banco. BEGIN IMMEDIATE inicia uma transação de escrita antes da decisão, reduzindo problemas de promoção de uma leitura para escrita. Em PostgreSQL o controle de concorrência usa MVCC (múltiplas versões de linhas), e podemos bloquear linhas específicas. Não extrapole o comportamento de um banco para o outro.

## 4. Isolamento e anomalias

Uma leitura suja observa dados ainda não confirmados. Uma leitura não repetível ocorre quando duas leituras da mesma linha dentro da transação retornam versões diferentes. Uma leitura fantasma envolve mudanças no conjunto de linhas que corresponde a uma consulta. Write skew pode ocorrer quando duas transações atualizam linhas distintas, mas a combinação viola uma regra que depende de ambas.

No PostgreSQL, Read Committed usa snapshots por instrução, Repeatable Read usa um snapshot estável e Serializable procura garantir um resultado equivalente a alguma ordem serial. Operações em Serializable podem abortar e precisam de retry da transação inteira. A implementação exata depende do banco; consulte a documentação em vez de assumir que todos oferecem a mesma semântica.

Exemplo de write skew: dois médicos estão de plantão; ambos verificam que o outro está disponível e removem a si mesmos. Cada alteração isolada é válida, mas o hospital fica sem plantonista. Um lock em uma linha representando o plantão, ou Serializable com retry, pode proteger o invariante.

## 5. O que ACID não resolve

Uma transferência local pode ser ACID. Enviar um e-mail, chamar um provedor de pagamentos ou publicar no broker em seguida não participa automaticamente da mesma transação. Se a aplicação cair após o commit e antes do publish, a alteração existe sem evento. O padrão transactional outbox grava o evento pendente na mesma transação e publica posteriormente, com deduplicação no consumidor.

Durabilidade também não substitui backups. Configure backups, restauração testada e objetivos de recuperação. Monitore abortos, deadlocks, espera de locks, latência de commit e erros de armazenamento.

## Exercícios

- Tente transferir mais que o saldo. Verifique que nenhum saldo muda.
- Tente creditar uma conta inexistente. O débito deve ser revertido.
- Execute transferências concorrentes de 800 centavos a partir de um saldo de 1000: apenas uma pode ocorrer.
- Crie um registro de outbox na mesma transação e simule falha antes da publicação.

## Nota de validação

Rollback por falha simulada e por destino inexistente, além do commit, reproduzidos localmente em um teste equivalente. Os exemplos representam laboratórios locais, não validação de sistemas de produção.

## Referências

- [SQLite — transações](https://www.sqlite.org/lang_transaction.html)
- [SQLite — atomic commit](https://www.sqlite.org/atomiccommit.html)
- [PostgreSQL — isolamento](https://www.postgresql.org/docs/current/transaction-iso.html)
- [Python — sqlite3](https://docs.python.org/3/library/sqlite3.html)

Próxima aula: [Idempotência](/radar-tech-diario/artigos/fundamentos-03-idempotencia/).
