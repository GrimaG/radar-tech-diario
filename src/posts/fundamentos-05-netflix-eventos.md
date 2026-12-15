---
title: "Arquitetura orientada a eventos na Netflix: Kafka, Flink e Data Mesh"
description: "Entenda Kafka, Flink e Data Mesh na Netflix e implemente um pipeline integrado com API Gateway, Kafka e PostgreSQL."
category: "Fundamentos"
date: "2026-12-15"
minutes: 22
tags: ["Netflix","Kafka","Apache Flink","Streaming","Eventos","Sistemas Distribuídos","Idempotência"]
cover: "/images/fundamentos-05-netflix-eventos-cover.svg"
coverAlt: "Reconstrução do RDG descrito pela Netflix: API Gateway, Kafka, Flink e Data Mesh."
foundationOrder: 5
draft: false
reviewed: false
---


## Por que a Netflix usa eventos?

Um sistema de streaming de vídeo precisa lidar com ações de usuários, mudanças de catálogo, telemetria e muitos consumidores internos. Uma chamada síncrona para cada consumidor acoplaria a experiência do cliente ao tempo e à disponibilidade de todos esses sistemas.

No [artigo sobre Real-Time Distributed Graph (RDG)](https://netflixtechblog.com/how-and-why-netflix-built-a-real-time-distributed-graph-part-1-ingesting-and-processing-data-80113e124acc), a Netflix descreve um pipeline em que ações dos membros chegam por um API Gateway, são registradas em tópicos Kafka e processadas por jobs Flink. Os processadores filtram, enriquecem e transformam eventos em entidades e relações para o grafo. É uma arquitetura de um caso de uso específico, não a descrição de todos os sistemas da empresa.

O [artigo Data Mesh de agosto de 2022](https://netflixtechblog.com/data-mesh-a-data-movement-and-processing-platform-netflix-1288bcab2873) explica uma plataforma que conecta processadores por tópicos Kafka e utiliza esquemas Avro. Keystone foi uma geração anterior de infraestrutura de processamento. O termo Data Mesh aqui identifica um produto interno, não implica que todo conceito organizacional de data mesh seja utilizado da mesma maneira.

![Reconstrução do RDG descrito pela Netflix: API Gateway, Kafka, Flink e Data Mesh.](/radar-tech-diario/images/fundamentos-05-netflix-eventos-flow.svg)

*Diagrama original de estudo. Referência conceitual: [documentação ou publicação técnica](https://netflixtechblog.com/how-and-why-netflix-built-a-real-time-distributed-graph-part-1-ingesting-and-processing-data-80113e124acc). Não é uma figura oficial.*

## Conceitos fundamentais

Um **evento** descreve algo ocorrido, por exemplo VideoStarted. Um comando solicita uma ação, por exemplo StartVideo. Um log de eventos preserva registros por um período de retenção e permite leitura independente por consumidores.

Kafka organiza registros em tópicos e partições. Um produtor pode escolher uma chave para manter eventos de uma entidade na mesma partição. A ordem é garantida dentro de uma partição, não entre todas. Consumidores de um mesmo grupo compartilham partições; grupos diferentes podem ler o mesmo tópico independentemente. O progresso de leitura é representado por offsets por partição; em um consumer group, offsets confirmados são associados ao grupo.

Flink processa fluxos continuamente e pode manter estado, como contadores por usuário ou janelas de tempo. Event time é o instante representado pelo evento; processing time é o instante em que o processamento acontece. Dados podem chegar atrasados; watermarks ajudam a representar o progresso temporal estimado, mas exigem políticas explícitas para dados tardios.

O esquema estabelece o contrato da mensagem. Uma mudança de campo pode quebrar consumidores antigos; mantenha compatibilidade e políticas de evolução. CDC captura mudanças do banco e pode alimentar pipelines, mas uma mudança em uma linha não é necessariamente equivalente a um evento de domínio com significado de negócio.

## Backpressure, replay e evolução

Se o consumidor processa 5 mil eventos por segundo e chegam 8 mil, o atraso cresce 3 mil por segundo. Aumentar partições e workers pode ajudar se as chaves estiverem bem distribuídas; uma chave extremamente popular pode se tornar um hotspot. O armazenamento e o destino precisam acompanhar o throughput.

Replay permite reconstruir projeções e corrigir erros, mas só enquanto os registros necessários existirem. Em uma reconstrução, use uma nova geração da projeção e troque os leitores após validar a consistência. Evite publicar efeitos irreversíveis novamente.

Arquitetura orientada a eventos não implica necessariamente event sourcing. Event sourcing usa o histórico de eventos como fonte de verdade do estado de negócio. Um sistema pode manter um banco relacional como fonte de verdade e emitir eventos para integração. CQRS, por sua vez, separa modelos de leitura e escrita; não exige event sourcing.


## Laboratório prático — pipeline de playback com Kafka

O objetivo é construir uma projeção durável de segundos assistidos por perfil, mesmo quando uma mensagem é entregue mais de uma vez. Este é um projeto inspirado no pipeline descrito pela Netflix, não uma implementação oficial de RDG ou Data Mesh. Ele usa um consumer Python em vez de Flink; event time, watermarks e checkpoints distribuídos não são implementados aqui. Para estudar esses mecanismos, consulte o artigo de Flink.

> **Validação:** os arquivos abaixo correspondem ao projeto no GitHub. A execução end-to-end com Docker ainda não foi realizada neste ambiente; todos os outputs de execução abaixo são esperados.

### 1. Topologia e contrato

```text
Client (curl / smoke.py)
  | HTTP POST /events :8080
  v
gateway (Nginx :80)
  | HTTP :8000
  v
api (Flask + Kafka Producer)
  | Kafka :9092, topic playback.v1, key=profile
  v
kafka (3 partitions)
  | group projection-v1
  v
consumer (processo Python independente)
  | SQL :5432, commit da transação
  v
db (PostgreSQL: processed + projection)

GET /profiles/{profile}: gateway -> api -> db
Offset confirmado: consumer -> kafka, após commit SQL
```

O contrato de entrada contém event_id (estável nos retries), profile (chave de particionamento) e seconds (inteiro de 1 a 3600). A API responde 202 após confirmação do broker, não após processamento do consumer. A projeção é eventualmente consistente.

### 2. Ambiente e instalação

Instale [Docker Engine/Desktop](https://docs.docker.com/get-docker/), [Docker Compose v2](https://docs.docker.com/compose/install/) e [Git](https://git-scm.com/downloads). Os containers fornecem Python 3.12, Kafka 3.9.1, PostgreSQL 16 e Nginx 1.27; não é necessário instalar esses runtimes na máquina. As dependências Python são [Flask 3.1.0](https://flask.palletsprojects.com/), [confluent-kafka 2.8.0](https://docs.confluent.io/platform/current/clients/confluent-kafka-python/html/index.html) e [Psycopg 3.2.6](https://www.psycopg.org/psycopg3/docs/). Consulte também [Kafka](https://kafka.apache.org/39/getting-started/quickstart/), [PostgreSQL 16](https://www.postgresql.org/docs/16/) e [Nginx](https://nginx.org/en/docs/). O Dockerfile instala as bibliotecas via pip; json, signal, threading, time e urllib são módulos padrão.

```bash
git clone https://github.com/GrimaG/radar-tech-diario.git
cd radar-tech-diario/labs/fundamentos-05-netflix-eventos
docker compose version
```

[Projeto completo e README no GitHub](https://github.com/GrimaG/radar-tech-diario/tree/main/labs/fundamentos-05-netflix-eventos).

```text
fundamentos-05-netflix-eventos/
  compose.yaml
  Dockerfile
  requirements.txt
  nginx.conf
  schema.sql
  api.py
  consumer.py
  smoke.py
  README.md
```

### 3. Infraestrutura e build

O Compose provisiona o broker Kafka em KRaft, cria o topic antes dos serviços Python, inicializa as tabelas PostgreSQL e expõe somente o gateway ao host, na porta 8080. Os volumes mantêm os dados entre reinicializações. O broker único e as credenciais locais são deliberadamente de laboratório: não representam configuração HA ou segura de produção.

### `compose.yaml`

```yaml
services:
  kafka:
    image: apache/kafka:3.9.1
    environment:
      KAFKA_NODE_ID: 1
      KAFKA_PROCESS_ROLES: broker,controller
      KAFKA_LISTENERS: PLAINTEXT://:9092,CONTROLLER://:9093
      KAFKA_ADVERTISED_LISTENERS: PLAINTEXT://kafka:9092
      KAFKA_CONTROLLER_LISTENER_NAMES: CONTROLLER
      KAFKA_LISTENER_SECURITY_PROTOCOL_MAP: PLAINTEXT:PLAINTEXT,CONTROLLER:PLAINTEXT
      KAFKA_INTER_BROKER_LISTENER_NAME: PLAINTEXT
      KAFKA_CONTROLLER_QUORUM_VOTERS: 1@kafka:9093
      KAFKA_OFFSETS_TOPIC_REPLICATION_FACTOR: 1
      KAFKA_TRANSACTION_STATE_LOG_REPLICATION_FACTOR: 1
      KAFKA_TRANSACTION_STATE_LOG_MIN_ISR: 1
      KAFKA_GROUP_INITIAL_REBALANCE_DELAY_MS: 0
      KAFKA_AUTO_CREATE_TOPICS_ENABLE: "false"
      KAFKA_LOG_DIRS: /tmp/kraft-combined-logs
    volumes: [kafka-data:/tmp/kraft-combined-logs]
    healthcheck:
      test: ["CMD-SHELL", "/opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:9092 --list"]
      interval: 5s
      timeout: 10s
      retries: 30
  topics:
    image: apache/kafka:3.9.1
    depends_on:
      kafka: {condition: service_healthy}
    entrypoint: ["/opt/kafka/bin/kafka-topics.sh"]
    command: ["--bootstrap-server","kafka:9092","--create","--if-not-exists","--topic","playback.v1","--partitions","3","--replication-factor","1"]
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
  api:
    build: .
    command: ["python","api.py"]
    depends_on:
      topics: {condition: service_completed_successfully}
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
      api: {condition: service_healthy}
  consumer:
    build: .
    command: ["python","consumer.py"]
    depends_on:
      topics: {condition: service_completed_successfully}
      db: {condition: service_healthy}
  smoke:
    build: .
    command: ["python","smoke.py"]
    profiles: ["test"]
    depends_on: [gateway, consumer]
volumes:
  kafka-data:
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
confluent-kafka==2.8.0
psycopg[binary]==3.2.6
```

### 4. API Gateway

Nginx encaminha as chamadas HTTP ao serviço api, limita o tamanho do request e configura timeouts. O cliente não precisa conhecer o endereço interno do producer ou do banco.

### `nginx.conf`

```nginx
server {
  listen 80;
  client_max_body_size 16k;
  location / {
    proxy_pass http://api:8000;
    proxy_connect_timeout 2s;
    proxy_read_timeout 12s;
  }
}
```

### 5. Producer — API independente

A API valida o contrato, publica em playback.v1 usando profile como key e aguarda o delivery callback antes de retornar 202. Em caso de resposta incerta, o cliente deve repetir o mesmo event_id. A idempotência do producer Kafka não substitui a deduplicação de requests HTTP.

### `api.py`

```python
import json
from flask import Flask, request, jsonify
from confluent_kafka import Producer
import psycopg

app = Flask(__name__)
producer = Producer({"bootstrap.servers": "kafka:9092", "enable.idempotence": True,
                     "acks": "all", "delivery.timeout.ms": 8000})
DSN = "postgresql://lab:local-only@db/lab"

@app.get("/health")
def health():
    return {"status": "ok"}

@app.post("/events")
def publish():
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return {"error": "invalid event"}, 400
    event_id, profile, seconds = (data.get(k) for k in ("event_id", "profile", "seconds"))
    if not (isinstance(event_id, str) and 0 < len(event_id) <= 100
            and isinstance(profile, str) and 0 < len(profile) <= 100
            and type(seconds) is int and 0 < seconds <= 3600):
        return {"error": "invalid event"}, 400
    # Um producer por processo; delivery callback pertence à mensagem.
    from threading import Event
    done, errors = Event(), []
    def delivered(err, _msg):
        if err:
            errors.append(str(err))
        done.set()
    try:
        producer.produce("playback.v1", key=profile, value=json.dumps(data),
                         on_delivery=delivered)
    except (BufferError, RuntimeError):
        return {"error": "broker unavailable"}, 503
    import time
    deadline = time.monotonic() + 9
    while not done.is_set() and time.monotonic() < deadline:
        producer.poll(0.1)
    if not done.is_set() or errors:
        return {"error": "delivery uncertain; retry same event_id"}, 503
    return jsonify(event_id=event_id), 202

@app.get("/profiles/<profile>")
def projection(profile):
    with psycopg.connect(DSN) as db:
        row = db.execute("SELECT seconds FROM projection WHERE profile=%s", (profile,)).fetchone()
    return {"seconds": row[0] if row else 0}

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8000, threaded=True)
```

### 6. Consumer e persistência

A primary key de processed é a barreira de deduplicação. A atualização de projection e o registro de processed compartilham a transação. Um crash após o commit SQL e antes do commit do offset gera redelivery, sem incrementar o contador novamente. Um payload diferente com o mesmo ID gera erro e exige intervenção: este projeto não implementa DLQ.

### `schema.sql`

```sql
CREATE TABLE processed (event_id text PRIMARY KEY, profile text NOT NULL, seconds integer NOT NULL);
CREATE TABLE projection (profile text PRIMARY KEY, seconds bigint NOT NULL CHECK (seconds >= 0));
```

### `consumer.py`

```python
import json
import signal
from confluent_kafka import Consumer
import psycopg

running = True
def stop(*_):
    global running
    running = False
signal.signal(signal.SIGTERM, stop)
signal.signal(signal.SIGINT, stop)
consumer = Consumer({"bootstrap.servers": "kafka:9092", "group.id": "projection-v1",
                     "enable.auto.commit": False, "auto.offset.reset": "earliest"})
consumer.subscribe(["playback.v1"])
try:
    with psycopg.connect("postgresql://lab:local-only@db/lab", autocommit=True) as db:
        while running:
            msg = consumer.poll(1)
            if msg is None:
                continue
            if msg.error():
                raise RuntimeError(msg.error())
            e = json.loads(msg.value())
            # Deduplicação e efeito compartilham a mesma transação.
            with db.transaction():
                row = db.execute("INSERT INTO processed VALUES (%s,%s,%s) ON CONFLICT DO NOTHING RETURNING event_id",
                                 (e["event_id"], e["profile"], e["seconds"])).fetchone()
                if row:
                    db.execute("INSERT INTO projection VALUES (%s,%s) ON CONFLICT(profile) DO UPDATE SET seconds=projection.seconds+EXCLUDED.seconds",
                               (e["profile"], e["seconds"]))
                else:
                    prior = db.execute("SELECT profile, seconds FROM processed WHERE event_id=%s",
                                       (e["event_id"],)).fetchone()
                    if prior != (e["profile"], e["seconds"]):
                        raise ValueError("conflicting event_id: operator intervention required")
            consumer.commit(message=msg, asynchronous=False)
            print(f"partition={msg.partition()} offset={msg.offset()} new={bool(row)}", flush=True)
finally:
    consumer.close()
```

### 7. Execute o fluxo completo

Terminal A: valide a configuração, suba os serviços e observe o consumer.

```bash
docker compose config
docker compose up -d --build
docker compose ps
docker compose logs -f consumer
```

O serviço topics deve terminar com código 0; gateway, api, kafka, db e consumer devem estar ativos. Se o broker não ficar healthy, consulte docker compose logs kafka topics; para a API, docker compose logs api gateway.

Terminal B: publique pelo gateway duas vezes o mesmo evento (use IDs novos se repetir o exercício com volumes existentes).

```bash
curl -i -X POST http://localhost:8080/events \
  -H 'Content-Type: application/json' \
  -d '{"event_id":"play-001","profile":"viewer-001","seconds":15}'
curl -i -X POST http://localhost:8080/events \
  -H 'Content-Type: application/json' \
  -d '{"event_id":"play-001","profile":"viewer-001","seconds":15}'
curl http://localhost:8080/profiles/viewer-001
```

Saídas esperadas: duas respostas HTTP 202; no consumer, duas linhas com partition e offset e new=True / new=False para uma primeira execução em ambiente limpo. Depois da convergência, GET retorna {"seconds":15}, não 30. O número real da partição e dos offsets depende do broker.

Inspecione o topic, o progresso do grupo e o efeito persistido:

```bash
docker compose exec kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:9092 --describe --topic playback.v1
docker compose exec kafka /opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server kafka:9092 --describe --group projection-v1
docker compose exec db psql -U lab -d lab -c 'SELECT * FROM processed;'
docker compose exec db psql -U lab -d lab -c 'SELECT * FROM projection;'
```

O registro de play-001 aparece uma vez em processed. A projeção de viewer-001 deve conter 15 segundos.

### 8. Teste automatizado e falha parcial

O smoke é um cliente independente, que usa IDs aleatórios, publica duas vezes e verifica a projeção pela API através do gateway.

### `smoke.py`

```python
import json, time, uuid, urllib.request
base = "http://gateway"
profile = uuid.uuid4().hex
data = json.dumps({"event_id": uuid.uuid4().hex, "profile": profile, "seconds": 1}).encode()
for _ in range(2):
    with urllib.request.urlopen(urllib.request.Request(base+"/events", data=data, headers={"Content-Type":"application/json"}), timeout=15) as r:
        assert r.status == 202
for _ in range(60):
    with urllib.request.urlopen(base+"/profiles/"+profile, timeout=3) as r:
        if json.load(r)["seconds"] == 1:
            break
    time.sleep(0.5)
else:
    raise AssertionError("projection did not converge")
time.sleep(2)
with urllib.request.urlopen(base+"/profiles/"+profile, timeout=3) as r:
    assert json.load(r)["seconds"] == 1
print("projection: +1 (duplicate did not change total)")
```

```bash
docker compose run --rm smoke
```

Output esperado: `projection: +1 (duplicate did not change total)`.

Agora interrompa somente o consumer, envie outro evento pelo gateway e consulte a projeção:

```bash
docker compose stop consumer
curl -i -X POST http://localhost:8080/events \
  -H 'Content-Type: application/json' \
  -d '{"event_id":"play-002","profile":"viewer-001","seconds":5}'
curl http://localhost:8080/profiles/viewer-001
docker compose start consumer
docker compose logs --tail=20 consumer
curl http://localhost:8080/profiles/viewer-001
```

Esperado após o restart e convergência: 20 segundos no perfil usado no exercício anterior. Enquanto o consumer estava parado, o broker aceitou o evento e a projeção permaneceu em 15. Se o GET ainda retornar 15 após o restart, aguarde o processamento e consulte os logs/lag. Repetir play-002 com o mesmo payload não aumenta o total.

Para limpar, use `docker compose down`; `docker compose down -v` apaga também os volumes locais e seus dados.

### 9. Limites e extensões

A semântica é at-least-once no transporte com efeito idempotente no banco, não exactly-once global. O broker único não testa tolerância à perda do nó. O healthcheck HTTP não verifica toda a cadeia; uma versão de produção deve separar liveness de readiness, instrumentar lag, latência, erros e throughput, proteger o gateway e as conexões, configurar replicação, e tratar eventos inválidos. Para replay integral, use uma nova projeção e um novo grupo ou coordene reset dos offsets e da deduplicação; mudar offsets isoladamente não reconstitui a projeção.

## Exercícios

- Adicione outro consumer group com uma projeção separada, sem modificar a original.
- Implemente uma DLQ para conflitos de event_id, com teste de integração.
- Compare publicação direta e transactional outbox quando a API também precisa gravar estado.
- Implemente um job Flink real com event time, watermarks e checkpoint, e compare suas garantias com este consumer.

## Referências

- [Netflix — RDG: ingestão e processamento](https://netflixtechblog.com/how-and-why-netflix-built-a-real-time-distributed-graph-part-1-ingesting-and-processing-data-80113e124acc)
- [Netflix — Data Mesh](https://netflixtechblog.com/data-mesh-a-data-movement-and-processing-platform-netflix-1288bcab2873)
- [Netflix — Keystone](https://netflixtechblog.com/keystone-real-time-stream-processing-platform-a3ee651812a)
- [Apache Kafka — documentação](https://kafka.apache.org/documentation/)
- [Apache Flink — processamento stateful](https://nightlies.apache.org/flink/flink-docs-stable/docs/concepts/stateful-stream-processing/)

O diagrama é uma reconstrução conceitual original da seção Ingestion and Processing e Processing Data with Apache Flink do [Netflix TechBlog (RDG, Part 1)](https://netflixtechblog.com/how-and-why-netflix-built-a-real-time-distributed-graph-part-1-ingesting-and-processing-data-80113e124acc). Ele representa os componentes e relações descritos no texto, não uma cópia da figura oficial.

Continue com o [estudo sobre Flink e checkpoints](/radar-tech-diario/artigos/2026-12-15-flink-blue-green-checkpoints/).
