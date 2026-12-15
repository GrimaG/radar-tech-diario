---
title: "Concorrência: threads, race conditions, locks e atomicidade"
description: "Entenda por que operações aparentemente simples falham quando executadas em paralelo e como proteger invariantes."
category: "Fundamentos"
date: "2026-12-15"
minutes: 20
tags: ["Concorrência","Python","Atomicidade","Threads","Sistemas Distribuídos","Engenharia de Software"]
cover: "/images/fundamentos-01-concorrencia-cover.svg"
coverAlt: "Comparação entre atualização perdida e região crítica protegida por lock."
foundationOrder: 1
draft: false
reviewed: false
---


## O problema que vamos resolver

Imagine duas pessoas tentando reservar o último ingresso de um evento. O sistema consulta o estoque, verifica que existe uma unidade e confirma a reserva. Se duas requisições consultam o estoque antes de qualquer uma atualizá-lo, ambas podem confirmar a mesma vaga.

Esse problema não depende de uma linguagem específica. Ele surge quando diferentes fluxos de execução interagem com estado compartilhado e o resultado depende da ordem em que suas operações ocorrem.

Ao concluir este capítulo, você deverá distinguir concorrência de paralelismo, reconhecer uma race condition, usar um mutex e entender por que um lock local não resolve concorrência entre servidores.

## 1. Concorrência versus paralelismo

Concorrência é organizar tarefas cujos períodos de execução se sobrepõem. Paralelismo é executar efetivamente operações ao mesmo tempo, por exemplo em núcleos diferentes. Uma aplicação pode ser concorrente em um único núcleo: o sistema operacional alterna entre tarefas enquanto uma aguarda I/O.

Uma thread compartilha a memória do processo com outras threads. Processos normalmente possuem espaços de memória separados. Corrotinas, por sua vez, são tarefas que podem ceder a execução em pontos de suspensão. Nenhuma dessas abstrações elimina a necessidade de proteger estado compartilhado.

![Comparação entre atualização perdida e região crítica protegida por lock.](/radar-tech-diario/images/fundamentos-01-concorrencia-flow.svg)

*Diagrama original de estudo. Referência conceitual: [documentação ou publicação técnica](https://docs.python.org/3/library/threading.html). Não é uma figura oficial.*

### A corrida pelo último ingresso

Uma operação de leitura e escrita pode ser dividida em três etapas: ler estoque, tomar uma decisão e gravar o novo valor. Se A e B leem 1, ambas decidem vender. Cada uma grava 0; o estoque final parece correto, mas duas vendas foram confirmadas. Isso é uma atualização perdida combinada com violação de um invariante de negócio.

## 4. Locks, CAS e bancos de dados

Em um único processo, um mutex é simples. Em dois pods Kubernetes, cada um tem sua própria memória e seu próprio lock. Ambos podem vender o mesmo ingresso. Nesse cenário, proteja o recurso no banco compartilhado.

```sql
UPDATE tickets
SET stock = stock - 1
WHERE event_id = 42 AND stock > 0;
```

Se exatamente uma linha foi alterada, a reserva ganhou a disputa; caso contrário, não havia estoque ou o evento não existia. Se a criação da reserva exige outra tabela, execute ambas as operações na mesma transação. Não faça uma leitura desprotegida seguida de uma escrita baseada em valor antigo.

Outra técnica é controle otimista por versão (compare-and-set): atualize somente se a versão atual corresponde àquela que foi lida. Se outra transação já alterou a versão, releia e decida se deve tentar novamente. Funciona bem quando colisões são raras; sob alta contenção pode aumentar retries.

### GIL, deadlocks e contenção

O GIL de builds tradicionais do CPython não é um contrato que protege invariantes da aplicação. Há trocas de contexto e operações que liberam o GIL; builds sem GIL também existem. Use primitivas explícitas. Um deadlock acontece quando tarefas aguardam recursos em ciclo. Para reduzi-lo, adquira locks em ordem consistente e evite manter um lock durante chamadas remotas. Monitore tempo de espera, filas e latência, não só CPU.


## Laboratório prático — duas réplicas de API e PostgreSQL

> **Validação:** projeto existente no GitHub; a execução Docker end-to-end ainda não foi realizada neste ambiente. Outputs de execução são esperados, não medidos.

O domínio é transferência entre contas, em centavos. Nginx distribui requisições HTTP entre api1 e api2, processos independentes com o mesmo código. Ambos usam PostgreSQL como estado compartilhado. O cliente smoke cria threads concorrentes em outro container. A soma inicial é 20000; saldos não podem ficar negativos; cada request_id deve ter um único efeito.

```text
smoke (10 threads) / curl
  -> gateway :8080 (Nginx)
  -> api1:8000 OU api2:8000
  -> db:5432 (accounts + transfers)
```

### Ambiente e estrutura

Instale [Docker Compose v2](https://docs.docker.com/compose/install/), [Docker](https://docs.docker.com/get-docker/) e [Git](https://git-scm.com/downloads). O build instala [Flask 3.1.0](https://flask.palletsprojects.com/) e [Psycopg 3.2.6](https://www.psycopg.org/psycopg3/docs/); [PostgreSQL 16](https://www.postgresql.org/docs/16/) e [Nginx 1.27](https://nginx.org/en/docs/) rodam em containers. Não é necessário instalar Python localmente. Veja [o projeto completo](https://github.com/GrimaG/radar-tech-diario/tree/main/labs/fundamentos-02-acid).

```bash
git clone https://github.com/GrimaG/radar-tech-diario.git
cd radar-tech-diario/labs/fundamentos-02-acid
```

### Infraestrutura

Compose aguarda o banco ficar healthy e depois inicia duas réplicas. Somente o gateway é acessível a partir do host, pela porta 8080; o volume db-data preserva estado. O cliente smoke pertence ao profile test e é iniciado sob demanda.

### `compose.yaml`

```yaml
services:
  db:
    image: postgres:16-alpine
    environment:
      POSTGRES_USER: lab
      POSTGRES_PASSWORD: local-only
      POSTGRES_DB: lab
    volumes:
      - db-data:/var/lib/postgresql/data
      - ./schema.sql:/docker-entrypoint-initdb.d/01-schema.sql:ro
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U lab -d lab"]
      interval: 3s
      timeout: 3s
      retries: 30
  api1:
    build: .
    command: ["python","api.py"]
    depends_on:
      db: {condition: service_healthy}
    healthcheck:
      test: ["CMD","python","-c","import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"]
      interval: 3s
      timeout: 3s
      retries: 20
  api2:
    build: .
    command: ["python","api.py"]
    depends_on:
      db: {condition: service_healthy}
    healthcheck:
      test: ["CMD","python","-c","import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"]
      interval: 3s
      timeout: 3s
      retries: 20
  gateway:
    image: nginx:1.27-alpine
    ports: ["127.0.0.1:8080:80"]
    volumes: ["./nginx.conf:/etc/nginx/conf.d/default.conf:ro"]
    depends_on:
      api1: {condition: service_healthy}
      api2: {condition: service_healthy}
  smoke:
    build: .
    command: ["python","smoke.py"]
    profiles: ["test"]
volumes:
  db-data:
```

### `Dockerfile`

```dockerfile
FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
```

### `requirements.txt`

```text
Flask==3.1.0
psycopg[binary]==3.2.6
```

### `nginx.conf`

```nginx
upstream backend {
  server api1:8000;
  server api2:8000;
}
server {
  listen 80;
  location / {
    proxy_pass http://backend;
    proxy_connect_timeout 2s;
    proxy_read_timeout 8s;
    proxy_next_upstream off;
  }
}
```

### Estado e transação

A primary key de transfers coordena retries entre processos. O CHECK protege saldo não negativo; o código também verifica disponibilidade de saldo. A tabela de transferências registra a decisão aplicada ou rejeitada.

### `schema.sql`

```sql
CREATE TABLE accounts(id text PRIMARY KEY, balance bigint NOT NULL CHECK(balance>=0));
INSERT INTO accounts VALUES ('a',10000),('b',10000);
CREATE TABLE transfers(request_id text PRIMARY KEY, source text NOT NULL, destination text NOT NULL,
 amount bigint NOT NULL CHECK(amount>0), status text NOT NULL CHECK(status IN ('pending','applied','rejected')),
 CHECK(source<>destination));
```

O endpoint POST /transfers recebe request_id, source, destination e amount. A inserção concorrente com o mesmo ID é arbitrada pela constraint. A API compara o payload original quando o ID já existe. Com SELECT FOR UPDATE em ordem determinística, os dois saldos são protegidos até o commit; não há mutex compartilhado entre os containers. A API retorna 200 para transferência aplicada, 422 para saldo insuficiente, 409 para ID reutilizado com payload diferente e 503 para falhas SQL recuperáveis pelo cliente com o mesmo ID.

### `api.py`

```python
import os, socket
from flask import Flask, request, jsonify
import psycopg
app = Flask(__name__)
DSN = "postgresql://lab:local-only@db/lab"

@app.get("/health")
def health():
    return {"status":"ok"}

@app.get("/state")
def state():
    with psycopg.connect(DSN) as db:
        accounts = dict(db.execute("SELECT id,balance FROM accounts").fetchall())
        count = db.execute("SELECT count(*) FROM transfers WHERE status='applied'").fetchone()[0]
    return {"accounts":accounts,"applied":count}

@app.post("/transfers")
def transfer():
    d = request.get_json(silent=True) or {}
    if not isinstance(d,dict):
        return {"error":"invalid transfer"},400
    key, src, dst, amount = (d.get(k) for k in ("request_id","source","destination","amount"))
    if not (isinstance(key,str) and 0 < len(key)<=100 and src in ("a","b")
            and dst in ("a","b") and src!=dst and type(amount) is int and 0<amount<=10**9):
        return {"error":"invalid transfer"},400
    try:
        with psycopg.connect(DSN, autocommit=True) as db:
            with db.transaction():
                db.execute("SET LOCAL lock_timeout = '3s'")
                # O índice único serializa retries do mesmo identificador entre réplicas.
                row = db.execute("INSERT INTO transfers VALUES (%s,%s,%s,%s,'pending') ON CONFLICT DO NOTHING RETURNING request_id",
                                 (key,src,dst,amount)).fetchone()
                if not row:
                    old = db.execute("SELECT source,destination,amount,status FROM transfers WHERE request_id=%s",(key,)).fetchone()
                    if old[:3] != (src,dst,amount):
                        return {"error":"idempotency conflict"},409
                    status=old[3]
                else:
                    # Ordem fixa de aquisição: transações em sentidos opostos não invertem locks.
                    balances=dict(db.execute("SELECT id,balance FROM accounts WHERE id IN (%s,%s) ORDER BY id FOR UPDATE",(src,dst)).fetchall())
                    status="applied" if balances[src]>=amount else "rejected"
                    if status=="applied":
                        db.execute("UPDATE accounts SET balance=balance-%s WHERE id=%s",(amount,src))
                        db.execute("UPDATE accounts SET balance=balance+%s WHERE id=%s",(amount,dst))
                    db.execute("UPDATE transfers SET status=%s WHERE request_id=%s",(status,key))
        print(f"worker={socket.gethostname()} key={key} status={status}",flush=True)
        return jsonify(request_id=key,status=status), 200 if status=="applied" else 422
    except psycopg.Error as exc:
        print(f"database error sqlstate={exc.sqlstate}",flush=True)
        return {"error":"retry same request_id"},503

if __name__=="__main__":
    app.run(host="0.0.0.0",port=8000,threaded=True)
```

### Execute e observe

Terminal A:

```bash
docker compose config
docker compose up -d --build
docker compose ps
docker compose logs -f api1 api2
```

Terminal B, consulte o estado, envie o mesmo request duas vezes pelo gateway e consulte novamente:

```bash
curl http://localhost:8080/state
curl -i -X POST http://localhost:8080/transfers -H 'Content-Type: application/json' -d '{"request_id":"demo-001","source":"a","destination":"b","amount":100}'
curl -i -X POST http://localhost:8080/transfers -H 'Content-Type: application/json' -d '{"request_id":"demo-001","source":"a","destination":"b","amount":100}'
curl http://localhost:8080/state
docker compose exec db psql -U lab -d lab -c 'SELECT * FROM transfers;'
```

Em volumes novos, a primeira consulta mostra 10000 em cada conta. Após as duas requisições, a saída esperada é a=9900, b=10100, applied=1. Os logs identificam o worker que recebeu cada requisição; não é garantido que duas chamadas consecutivas cheguem a workers diferentes. Se repetir o exercício com volumes existentes, use outro ID ou preserve o ID para observar deduplicação.

### Cliente concorrente e falhas

O smoke faz 20 chamadas com uma mesma chave e dez chamadas com chaves distintas, testa conflito e saldo insuficiente, verifica a conservação de saldo e compensa o débito ao final.

### `smoke.py`

```python
import json, uuid, time, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor
BASE="http://gateway"
def call(path,data=None):
    for i in range(6):
        try:
            req=urllib.request.Request(BASE+path,data=None if data is None else json.dumps(data).encode(),
                headers={"Content-Type":"application/json"})
            with urllib.request.urlopen(req,timeout=10) as r:
                return r.status,json.load(r)
        except urllib.error.HTTPError as e:
            if e.code not in (502,503,504):
                return e.code,json.load(e)
        except OSError:
            pass
        time.sleep(min(2,0.1*2**i))
    raise RuntimeError("service unavailable")
def transfer(k,n,src="a",dst="b"):
    return call("/transfers",{"request_id":k,"source":src,"destination":dst,"amount":n})[0]
def uid(): return uuid.uuid4().hex
_,before=call("/state")
key=uid()
with ThreadPoolExecutor(max_workers=10) as pool:
    assert list(pool.map(lambda _:transfer(key,100),range(20)))==[200]*20
    assert list(pool.map(lambda _:transfer(uid(),10),range(10)))==[200]*10
assert transfer(key,101)==409
assert transfer(uid(),10**9)==422
_,after=call("/state")
assert after["accounts"]["a"]==before["accounts"]["a"]-200
assert after["accounts"]["b"]==before["accounts"]["b"]+200
assert after["applied"]==before["applied"]+11
assert sum(after["accounts"].values())==sum(before["accounts"].values())
assert transfer(uid(),200,"b","a")==200
print("PASS: duplicate, contention, conservation, rejection and conflict")
```

```bash
docker compose run --rm smoke
docker compose stop api1
docker compose run --rm smoke
docker compose start api1
docker compose restart db
curl http://localhost:8080/state
```

Output esperado do smoke: `PASS: duplicate, contention, conservation, rejection and conflict`. Os retries do cliente tratam 502/503/504 e falhas de conexão, reutilizando o payload. Ao reiniciar o banco, espere readiness antes de consultar. O volume deve preservar dados. O teste não injeta crash entre as duas atualizações SQL; isso é uma extensão importante para testar atomicidade sob falha real.

Em READ COMMITTED, locks de linha e a constraint preservam os invariantes do exemplo. SERIALIZABLE pode requerer retry da transação inteira (SQLSTATE 40001). Ordem fixa de locks reduz deadlocks neste fluxo; não é garantia para código externo. Nginx não repete POST automaticamente neste projeto. O laboratório não implementa autenticação, TLS, HA, outbox nem benchmarks.

Para parar, `docker compose down`. Para reset destrutivo, `docker compose down -v`.

## Exercícios

- Amplie o smoke para 100 tentativas e compare contenção e tempo de espera.
- Inverta a ordem de locks em uma versão experimental e teste deadlocks com timeout.
- Compare locks de linha e atualização condicional com controle otimista por versão.
- Implemente um teste local de threads que reproduza lost update com uma Barrier; compare com o lock distribuído pelo banco.

## Referências

- [Python — threading](https://docs.python.org/3/library/threading.html)
- [Python — concurrent.futures](https://docs.python.org/3/library/concurrent.futures.html)
- [PostgreSQL — isolamento de transações](https://www.postgresql.org/docs/current/transaction-iso.html)

Próxima aula: [ACID e transações](/radar-tech-diario/artigos/fundamentos-02-acid/).
