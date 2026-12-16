---
title: "ACID: transações, isolamento e durabilidade na prática"
description: "Aprenda a construir uma transferência atômica, provocar rollback e entender os níveis de isolamento."
category: "Fundamentos"
date: "2026-12-15"
minutes: 20
tags: ["ACID","SQL","PostgreSQL","Atomicidade","Concorrência","Bancos de Dados"]
cover: "/images/fundamentos-02-acid-cover.svg"
coverAlt: "Transferência de 100, com commit, rollback e os quatro princípios ACID."
foundationOrder: 2
draft: false
reviewed: false
---


## O problema

Em uma transferência bancária, debitar uma conta sem creditar a outra é uma falha grave. Executar duas instruções SQL separadas em autocommit não garante que ambas terão sucesso juntas. Precisamos definir uma fronteira transacional.

## 1. As quatro propriedades

**Atomicidade:** todas as alterações da transação são confirmadas ou nenhuma é. Não é sinônimo de isolamento.

**Consistência:** uma transação correta transforma um estado válido em outro válido, respeitando restrições e invariantes. O banco pode aplicar CHECK, UNIQUE e chaves estrangeiras, mas não conhece automaticamente todas as regras de negócio.

**Isolamento:** define como transações concorrentes observam e interferem umas nas outras. O nível escolhido determina quais anomalias são possíveis e quais operações podem precisar de retry.

**Durabilidade:** após confirmação, as alterações devem sobreviver às falhas cobertas pela configuração do banco. Isso depende também de armazenamento, política de sincronização e tipo de falha; não é uma promessa contra perda de todo o datacenter.

![Transferência de 100, com commit, rollback e os quatro princípios ACID.](/radar-tech-diario/images/fundamentos-02-acid-flow.svg)

*Diagrama original de estudo. Referência conceitual: [documentação ou publicação técnica](https://www.postgresql.org/docs/16/transaction-iso.html). Não é uma figura oficial.*

## 2. Isolamento e anomalias

Uma leitura suja observa dados ainda não confirmados. Uma leitura não repetível ocorre quando duas leituras da mesma linha dentro da transação retornam versões diferentes. Uma leitura fantasma envolve mudanças no conjunto de linhas que corresponde a uma consulta. Write skew pode ocorrer quando duas transações atualizam linhas distintas, mas a combinação viola uma regra que depende de ambas.

No PostgreSQL 16, Read Committed usa snapshots por instrução, Repeatable Read usa um snapshot estável desde a primeira instrução que acessa dados (também evita phantom reads, mas não write skew) e Serializable procura garantir um resultado equivalente a alguma ordem serial. Operações em Serializable podem abortar e precisam de retry da transação inteira. A implementação exata depende do banco; consulte a documentação em vez de assumir que todos oferecem a mesma semântica.

Exemplo de write skew: dois médicos estão de plantão; ambos verificam que o outro está disponível e removem a si mesmos. Cada alteração isolada é válida, mas o hospital fica sem plantonista. Um lock em uma linha representando o plantão, ou Serializable com retry, pode proteger o invariante.

## 3. O que ACID não resolve

Uma transferência local pode ser ACID. Enviar um e-mail, chamar um provedor de pagamentos ou publicar no broker em seguida não participa automaticamente da mesma transação. Se a aplicação cair após o commit e antes do publish, a alteração existe sem evento. O padrão transactional outbox grava o evento pendente na mesma transação e publica posteriormente, com deduplicação no consumidor.

Durabilidade também não substitui backups. Configure backups, restauração testada e objetivos de recuperação. Monitore abortos, deadlocks, espera de locks, latência de commit e erros de armazenamento.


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

Instale [Docker Compose v2](https://docs.docker.com/compose/install/), [Docker](https://docs.docker.com/get-docker/) e [Git](https://git-scm.com/downloads). O runtime do container é Python 3.12; json, uuid, time, random, urllib e concurrent.futures são módulos padrão. O build instala [Flask 3.1.0](https://flask.palletsprojects.com/) e [Psycopg 3.2.6](https://www.psycopg.org/psycopg3/docs/); [PostgreSQL 16](https://www.postgresql.org/docs/16/) e [Nginx 1.27](https://nginx.org/en/docs/) rodam em containers. Não é necessário instalar Python localmente. Veja [o projeto completo](https://github.com/GrimaG/radar-tech-diario/tree/main/labs/fundamentos-02-acid).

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
import socket
from flask import Flask, request, jsonify
import psycopg
app = Flask(__name__)
DSN = "postgresql://lab:local-only@db/lab"

@app.get("/health")
def health():
    try:
        with psycopg.connect(DSN, connect_timeout=2) as db:
            db.execute("SELECT 1")
        return {"status":"ok"}
    except psycopg.Error:
        return {"status":"unavailable"},503

@app.get("/state")
def state():
    # Uma única instrução usa o mesmo snapshot MVCC para saldos e contagem.
    with psycopg.connect(DSN, connect_timeout=2) as db:
        accounts, count = db.execute("""SELECT
            (SELECT jsonb_object_agg(id,balance) FROM accounts),
            (SELECT count(*) FROM transfers WHERE status='applied')""").fetchone()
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
        with psycopg.connect(DSN, autocommit=True, connect_timeout=2) as db:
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
import json, uuid, time, random, urllib.request, urllib.error
import psycopg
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
        time.sleep(random.uniform(0,min(2,0.1*2**i)))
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
# Falha real de uma instrução SQL após o débito: a transação deve abortar.
# A conexão independente observa o estado confirmado após o rollback.
dsn="postgresql://lab:local-only@db/lab"
_, baseline=call("/state")
try:
    with psycopg.connect(dsn) as db:
        db.execute("UPDATE accounts SET balance=balance-1 WHERE id='a'")
        db.execute("UPDATE accounts SET balance=-1 WHERE id='b'")
except psycopg.errors.CheckViolation:
    pass
else:
    raise AssertionError("constraint deveria abortar a transação")
assert call("/state")[1] == baseline, "débito parcial sobreviveu ao rollback"
# Dois snapshots READ COMMITTED podem divergir; REPEATABLE READ não.
for isolation, expected_delta in (("READ COMMITTED", 1), ("REPEATABLE READ", 0)):
    with psycopg.connect(dsn) as reader:
        reader.execute("SET TRANSACTION ISOLATION LEVEL " + isolation)
        first=reader.execute("SELECT balance FROM accounts WHERE id='b'").fetchone()[0]
        assert transfer(uid(),1)==200
        second=reader.execute("SELECT balance FROM accounts WHERE id='b'").fetchone()[0]
        assert second-first==expected_delta, (isolation,first,second)
    assert transfer(uid(),1,"b","a")==200
print("PASS: duplicate, contention, conservation, rejection and conflict")
print("PASS: rollback after SQL failure and MVCC isolation snapshots")
```

```bash
docker compose run --rm smoke
docker compose stop api1
docker compose run --rm smoke
docker compose start api1
docker compose restart db
curl http://localhost:8080/state
```

Output esperado do smoke: `PASS: duplicate, contention, conservation, rejection and conflict`. Os retries do cliente tratam 502/503/504 e falhas de conexão, reutilizando o payload e aplicando backoff exponencial com jitter. O endpoint /health consulta o banco; /state usa uma única instrução SQL para evitar misturar snapshots de saldos e contagem. Ao reiniciar o banco, espere readiness antes de consultar. O volume deve preservar dados. O smoke injeta uma violação de CHECK após um débito em uma conexão SQL independente, verifica rollback e compara snapshots READ COMMITTED e REPEATABLE READ. Não simula crash do processo nem prova recuperação de WAL. O output adicional esperado é `PASS: rollback after SQL failure and MVCC isolation snapshots`.

Em READ COMMITTED, locks de linha e a constraint preservam os invariantes do exemplo. SERIALIZABLE pode requerer retry da transação inteira (SQLSTATE 40001). Ordem fixa de locks reduz deadlocks neste fluxo; não é garantia para código externo. Nginx não repete POST automaticamente neste projeto. O laboratório não implementa autenticação, TLS, HA, outbox nem benchmarks.

Para parar, `docker compose down`. Para reset destrutivo, `docker compose down -v`.

## Exercícios

- Envie amount superior ao saldo e verifique que nenhuma conta muda.
- Injete falha entre débito e crédito e teste rollback real sem modificar o projeto-base.
- Dispare transferências concorrentes cujo total ultrapasse o saldo; verifique a conservação e a constraint.
- Implemente transactional outbox e teste recuperação de falha antes de publicar.

## Referências

- [SQLite — transações](https://www.sqlite.org/lang_transaction.html)
- [SQLite — atomic commit](https://www.sqlite.org/atomiccommit.html)
- [PostgreSQL — isolamento](https://www.postgresql.org/docs/16/transaction-iso.html)
- [Python — sqlite3](https://docs.python.org/3/library/sqlite3.html)

Próxima aula: [Idempotência](/radar-tech-diario/artigos/fundamentos-03-idempotencia/).
