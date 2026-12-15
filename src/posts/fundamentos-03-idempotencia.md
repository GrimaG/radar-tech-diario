---
title: "Idempotência: retries seguros em APIs, pagamentos e eventos"
description: "Construa um registro de idempotência transacional que resiste a chamadas duplicadas e concorrentes."
category: "Fundamentos"
date: "2026-12-15"
minutes: 6
tags: ["Idempotência","HTTP","APIs","SQL","ACID","Concorrência","Sistemas Distribuídos"]
cover: "/images/fundamentos-03-idempotencia-cover.svg"
coverAlt: "Requisição original e retry com a mesma chave, efeito e resposta persistidos atomicamente."
foundationOrder: 3
draft: false
reviewed: true
---

## 1. Por que a mesma operação pode chegar duas vezes?

Um cliente solicita a criação de um pedido. O servidor confirma a operação, mas a resposta se perde. O cliente recebe timeout e tenta novamente. Sem uma identidade estável, o servidor pode criar dois pedidos.

Uma operação idempotente possui o mesmo efeito pretendido quando repetida com a mesma identidade e parâmetros. A resposta pode variar: DELETE de um recurso pode retornar sucesso na primeira chamada e 404 na segunda, sem alterar o efeito final. A [RFC 9110](https://www.rfc-editor.org/rfc/rfc9110.html#section-9.2.2) define a semântica de métodos HTTP; PUT e DELETE são idempotentes por definição, ao contrário de POST em geral. Um POST pode ser projetado para deduplicar uma operação com uma chave de idempotência.

![Requisição original e retry com a mesma chave, efeito e resposta persistidos atomicamente.](/radar-tech-diario/images/fundamentos-03-idempotencia-flow.svg)

*Diagrama original de estudo. Referência conceitual: [documentação ou publicação técnica](https://aws.amazon.com/builders-library/timeouts-retries-and-backoff-with-jitter/). Não é uma figura oficial.*

## 2. Ambiente e instalação

Instale [Python 3.11+](https://www.python.org/downloads/). Módulos padrão: [sqlite3](https://docs.python.org/3/library/sqlite3.html), [hashlib](https://docs.python.org/3/library/hashlib.html), json, tempfile, concurrent.futures. Não há bibliotecas externas nem necessidade de pip.

```bash
mkdir idempotencia
cd idempotencia
python3 --version
# Salve o código abaixo como lab.py
python3 lab.py
```

Windows: use py -3 se python3 não estiver disponível.

## 3. Laboratório: criação idempotente de pedidos

```python
import sqlite3, json, hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor

def create_order(path, tenant, key, amount):
    if not tenant or not key or amount <= 0:
        raise ValueError("pedido invalido")
    payload = json.dumps({"amount":amount}, sort_keys=True)
    fingerprint = hashlib.sha256(payload.encode()).hexdigest()
    with closing(sqlite3.connect(path, timeout=5,
                                 isolation_level=None)) as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            row = db.execute(
                "SELECT hash, response FROM requests "
                "WHERE tenant=? AND key=?",
                (tenant,key)).fetchone()
            if row:
                if row[0] != fingerprint:
                    raise ValueError("chave reutilizada com outro payload")
                db.commit()
                return json.loads(row[1])
            cur = db.execute("INSERT INTO orders(tenant,amount) VALUES(?,?)",
                             (tenant,amount))
            response = {"order_id":cur.lastrowid,"amount":amount}
            db.execute("INSERT INTO requests VALUES(?,?,?,?)",
                       (tenant,key,fingerprint,json.dumps(response)))
            db.commit()
            return response
        except BaseException:
            db.rollback()
            raise

with TemporaryDirectory() as tmp:
    path = Path(tmp)/"orders.db"
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
        CREATE TABLE orders(id INTEGER PRIMARY KEY,
          tenant TEXT NOT NULL, amount INTEGER NOT NULL CHECK(amount>0));
        CREATE TABLE requests(tenant TEXT NOT NULL, key TEXT NOT NULL, hash TEXT NOT NULL,
          response TEXT NOT NULL, PRIMARY KEY(tenant,key));
        """)
    with ThreadPoolExecutor(2) as pool:
        a,b = pool.map(lambda _: create_order(path,"shop-a","abc",500),
                       range(2))
    assert a == b
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT count(*) FROM orders").fetchone()[0]==1
    try:
        create_order(path,"shop-a","abc",600)
    except ValueError:
        print("payload conflitante rejeitado")
    else:
        raise AssertionError("conflito nao detectado")
    print(a,b)
```

A saída esperada mostra uma mensagem de conflito e dois resultados iguais com order_id 1. O teste dispara duas tentativas concorrentes e verifica que só existe um pedido. A função é uma camada de serviço, não um servidor HTTP completo.

## 4. Passo a passo da solução

O cliente gera a chave uma vez, antes da primeira tentativa, e a reutiliza em retries. A chave não é autenticação: o servidor verifica a identidade do usuário e o escopo da operação. No exemplo, o tenant delimita o espaço de chaves; em produção inclua também a operação e, se necessário, o usuário.

A impressão digital do payload permite detectar reutilização indevida da chave. O exemplo usa um JSON simples com ordenação de campos; para formatos complexos defina regras de canonicalização, tipos e quais campos têm significado para a operação. A transação grava o pedido e a resposta juntos. Se ocorrer uma falha antes do commit, ambos são revertidos; depois do commit, a resposta pode ser recuperada mesmo se a conexão com o cliente foi perdida.

O BEGIN IMMEDIATE serializa escritores no SQLite. Em PostgreSQL, uma implementação de alta concorrência pode usar uma restrição UNIQUE e INSERT ... ON CONFLICT com controle transacional. Não faça SELECT, depois uma chamada externa e só então INSERT sem proteger a disputa.

### E se o efeito ocorrer em outro sistema?

Se a função chama uma operadora de pagamentos, não basta envolver a chamada em uma transação SQL local. O provedor pode aceitar a cobrança e o processo falhar antes de gravar a resposta. Use a chave de idempotência suportada pelo provedor e um estado persistente para reconciliar resultados desconhecidos. Caso o provedor não ofereça garantias adequadas, não prometa exactly-once.

## 5. Eventos e retenção

Um consumidor que recebe mensagens pelo menos uma vez pode guardar um event_id em uma tabela inbox com chave única. A alteração de negócio e a inclusão do ID devem estar na mesma transação. Confirme a mensagem apenas depois do commit. Se o consumidor cair entre commit e ack, a nova entrega encontra o registro existente.

A retenção da chave precisa cobrir a janela em que retries e replays são permitidos. Apagar o registro cedo demais permite a repetição de efeitos. Evite armazenar segredos e dados completos desnecessários na resposta persistida.

## Exercícios

1. Envie a mesma chave com outro tenant. Deve criar um pedido distinto.
2. Injete uma exceção entre INSERT de orders e INSERT de requests. Confirme que ambas as tabelas voltam ao estado anterior.
3. Construa uma API HTTP que leia Idempotency-Key, associe ao usuário autenticado e retorne conflito para payload diferente.
4. Modele estados PENDING, SUCCEEDED e UNKNOWN para uma cobrança externa e desenhe a reconciliação.

## Nota de validação

Criação concorrente com a mesma chave e rejeição de payload conflitante reproduzidas em um teste local equivalente. Os exemplos representam laboratórios locais, não validação de sistemas de produção.

## Referências

- [RFC 9110 — métodos idempotentes](https://www.rfc-editor.org/rfc/rfc9110.html#section-9.2.2)
- [SQLite — UPSERT](https://www.sqlite.org/lang_upsert.html)
- [AWS — timeouts, retries e backoff](https://aws.amazon.com/builders-library/timeouts-retries-and-backoff-with-jitter/)

Pré-requisito: [ACID](/radar-tech-diario/artigos/fundamentos-02-acid/). Próxima aula: [Sistemas distribuídos](/radar-tech-diario/artigos/fundamentos-04-sistemas-distribuidos/).
