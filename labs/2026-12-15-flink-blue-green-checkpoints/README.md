# Kafka and Flink recovery

## Laboratório prático — Kafka e Flink reais

> **Validação:** código correspondente ao projeto no GitHub; Docker end-to-end ainda não foi executado. Outputs esperados, não medidos.

Kafka recebe eventos no topic playback.v1; JobManager coordena o job e TaskManager executa a agregação por profile. O sink upsert-kafka publica o changelog em totals.v1. O volume /state armazena checkpoints e savepoints. O console producer e console consumer são processos separados. A porta 8081 dá acesso ao Dashboard do Flink. Não é uma réplica do blue-green gerenciado.

### Ambiente e instalação

Instale [Docker](https://docs.docker.com/get-docker/), [Compose](https://docs.docker.com/compose/install/) e [Git](https://git-scm.com/downloads). As imagens fornecem Flink 1.20.1 e Kafka 3.9.1; o Dockerfile instala o [Kafka SQL connector 3.3.0-1.20](https://central.sonatype.com/artifact/org.apache.flink/flink-sql-connector-kafka/3.3.0-1.20). Consulte [Flink Docker](https://nightlies.apache.org/flink/flink-docs-release-1.20/docs/deployment/resource-providers/standalone/docker/), [SQL Client](https://nightlies.apache.org/flink/flink-docs-release-1.20/docs/dev/table/sqlclient/) e [savepoints](https://nightlies.apache.org/flink/flink-docs-release-1.20/docs/ops/state/savepoints/).

[Projeto completo](https://github.com/GrimaG/radar-tech-diario/tree/main/labs/2026-12-15-flink-blue-green-checkpoints/)

```bash
git clone https://github.com/GrimaG/radar-tech-diario.git
cd radar-tech-diario/labs/2026-12-15-flink-blue-green-checkpoints/
```

### Infraestrutura, job e restore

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
      test: ["CMD-SHELL","/opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:9092 --list"]
      interval: 5s
      timeout: 10s
      retries: 30
  topics:
    image: apache/kafka:3.9.1
    depends_on:
      kafka: {condition: service_healthy}
    entrypoint: ["/bin/bash","-ec"]
    command:
      - |
        /opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:9092 --create --if-not-exists --topic playback.v1 --partitions 2 --replication-factor 1
        /opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:9092 --create --if-not-exists --topic totals.v1 --partitions 2 --replication-factor 1 --config cleanup.policy=compact
  jobmanager:
    build: .
    command: jobmanager
    ports: ["127.0.0.1:8081:8081"]
    environment:
      FLINK_PROPERTIES: |
        jobmanager.rpc.address: jobmanager
        taskmanager.numberOfTaskSlots: 2
        parallelism.default: 2
        jobmanager.memory.process.size: 1600m
        taskmanager.memory.process.size: 1728m
        execution.checkpointing.interval: 5s
        execution.checkpointing.dir: file:///state/checkpoints
        execution.checkpointing.savepoint-dir: file:///state/savepoints
        restart-strategy.type: fixed-delay
        restart-strategy.fixed-delay.attempts: 10
        restart-strategy.fixed-delay.delay: 3s
    volumes: ["state:/state","./:/opt/lab:ro"]
    depends_on:
      topics: {condition: service_completed_successfully}
  taskmanager:
    build: .
    command: taskmanager
    environment:
      FLINK_PROPERTIES: |
        jobmanager.rpc.address: jobmanager
        taskmanager.numberOfTaskSlots: 2
        parallelism.default: 2
        jobmanager.memory.process.size: 1600m
        taskmanager.memory.process.size: 1728m
        execution.checkpointing.interval: 5s
        execution.checkpointing.dir: file:///state/checkpoints
        execution.checkpointing.savepoint-dir: file:///state/savepoints
        restart-strategy.type: fixed-delay
        restart-strategy.fixed-delay.attempts: 10
        restart-strategy.fixed-delay.delay: 3s
    volumes: ["state:/state"]
    depends_on: [jobmanager]
volumes:
  kafka-data:
  state:
```

### `Dockerfile`

```dockerfile
FROM flink:1.20.1-scala_2.12-java17
USER root
ADD https://repo.maven.apache.org/maven2/org/apache/flink/flink-sql-connector-kafka/3.3.0-1.20/flink-sql-connector-kafka-3.3.0-1.20.jar /opt/flink/lib/flink-sql-connector-kafka-3.3.0-1.20.jar
RUN chmod 644 /opt/flink/lib/flink-sql-connector-kafka-3.3.0-1.20.jar && mkdir -p /state && chown flink:flink /state
USER flink
```

### `job.sql`

```sql
SET 'execution.attached' = 'false';
SET 'parallelism.default' = '2';
SET 'execution.checkpointing.interval' = '5s';
SET 'execution.checkpointing.mode' = 'EXACTLY_ONCE';
CREATE TABLE playback (profile STRING, seconds BIGINT) WITH (
 'connector'='kafka','topic'='playback.v1',
 'properties.bootstrap.servers'='kafka:9092','properties.group.id'='playback-flink-v1',
 'scan.startup.mode'='earliest-offset','format'='json'
);
CREATE TABLE totals (profile STRING,total_seconds BIGINT,PRIMARY KEY(profile) NOT ENFORCED) WITH (
 'connector'='upsert-kafka','topic'='totals.v1',
 'properties.bootstrap.servers'='kafka:9092','key.format'='json','value.format'='json',
 'sink.delivery-guarantee'='exactly-once','sink.transactional-id-prefix'='playback-totals-v1',
 'properties.transaction.timeout.ms'='120000'
);
INSERT INTO totals SELECT profile,SUM(seconds) FROM playback GROUP BY profile;
```

### `restore.sql.example`

```sql
SET 'execution.state-recovery.path' = 'file:///state/savepoints/REPLACE_WITH_ACTUAL_PATH';
SET 'execution.attached' = 'false';
SET 'parallelism.default' = '2';
SET 'execution.checkpointing.interval' = '5s';
SET 'execution.checkpointing.mode' = 'EXACTLY_ONCE';
CREATE TABLE playback (profile STRING, seconds BIGINT) WITH (
 'connector'='kafka','topic'='playback.v1',
 'properties.bootstrap.servers'='kafka:9092','properties.group.id'='playback-flink-v1',
 'scan.startup.mode'='earliest-offset','format'='json'
);
CREATE TABLE totals (profile STRING,total_seconds BIGINT,PRIMARY KEY(profile) NOT ENFORCED) WITH (
 'connector'='upsert-kafka','topic'='totals.v1',
 'properties.bootstrap.servers'='kafka:9092','key.format'='json','value.format'='json',
 'sink.delivery-guarantee'='exactly-once','sink.transactional-id-prefix'='playback-totals-v1',
 'properties.transaction.timeout.ms'='120000'
);
INSERT INTO totals SELECT profile,SUM(seconds) FROM playback GROUP BY profile;
```

### Execute o pipeline e observe checkpoints

1. Dockerfile instala Kafka SQL connector em todos os nós. Compose sobe Kafka KRaft, provisiona topics, JobManager e TaskManager. /state é compartilhado por volume.
2. job.sql define fonte replayable, agregação com estado por profile e sink upsert Kafka transacional. O checkpoint confirma estado e transações; consumer usa read_committed. Não execute dois jobs simultaneamente com mesmo transactional prefix.
```bash
docker compose config
docker compose up -d --build
docker compose ps
docker compose logs jobmanager taskmanager
docker compose exec jobmanager /opt/flink/bin/sql-client.sh -f /opt/lab/job.sql
docker compose exec jobmanager /opt/flink/bin/flink list -r
```
Aguarde dois slots no Dashboard http://localhost:8081. Em outro terminal Linux/macOS/WSL:
```bash
printf '%s\n' '{"profile":"alice","seconds":10}' '{"profile":"alice","seconds":20}' '{"profile":"bob","seconds":7}' | docker compose exec -T kafka /opt/kafka/bin/kafka-console-producer.sh --bootstrap-server kafka:9092 --topic playback.v1
docker compose exec kafka /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server kafka:9092 --topic totals.v1 --from-beginning --consumer-property isolation.level=read_committed --property print.key=true --timeout-ms 20000
```
Esperado: changelog com último total alice=30, bob=7. Updates intermediários podem existir. Aguarde checkpoint concluído no Dashboard e pare/reinicie TaskManager:
```bash
docker compose stop taskmanager
docker compose start taskmanager
docker compose logs -f jobmanager taskmanager
```
Esperado: job retorna a RUNNING. Envie um novo registro de alice com seconds=5 pelo mesmo console producer e confirme total 35, não 65. Se falhar, consulte logs e checkpoint.
3. Upgrade planejado: use ID real, pare com savepoint e copie o caminho retornado.
```bash
docker compose exec jobmanager /opt/flink/bin/flink stop --savepointPath file:///state/savepoints JOB_ID
```
Copie restore.sql.example para restore.sql e substitua o placeholder pelo caminho completo. Execute `docker compose exec jobmanager /opt/flink/bin/sql-client.sh -f /opt/lab/restore.sql`. Envie outro registro de alice com seconds=5 pelo console producer e consulte totals.v1 com read_committed; esperado total 40. O plano deve ser compatível com o savepoint. Este projeto tem downtime de parada, não prova zero downtime ou HA de JobManager. Timeout Kafka de 120 s precisa exceder checkpoint + recovery, dimensione para produção. Não há métricas medidas. `docker compose down -v` destrói os dados.

## Exercícios

- Compare o changelog upsert com um log append-only.
- Interrompa o TaskManager após um checkpoint e verifique os totais após recovery.
- Teste um restore compatível e meça o tempo de normalização do backlog.
- Compare uma falha antes e depois de um checkpoint, sem atribuir os resultados à AWS.

