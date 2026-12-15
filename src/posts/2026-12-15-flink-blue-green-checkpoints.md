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
reviewed: false
---


## A notícia

Em 14 de dezembro de 2026, a [AWS anunciou](https://aws.amazon.com/about-aws/whats-new/2026/12/managed-flink-reduces-downtime/) uma melhoria no serviço gerenciado de Apache Flink para aplicações que executam a versão 2.2 ou superior: operações de manutenção, atualização e escala passam a usar uma estratégia de transição blue-green. Segundo a AWS, a indisponibilidade é pelo menos 70% menor em relação ao Flink de código aberto, nas condições da comparação do fornecedor. A AWS não publicou nesse comunicado uma distribuição de tempos absolutos ou um benchmark reproduzível. A [cobertura externa de 15 de dezembro](https://letsdatascience.com/news/amazon-managed-service-for-apache-flink-cuts-update-downtime-8f1c00ab) observa essa limitação.

A aula separa três coisas que parecem iguais, mas não são: disponibilidade, consistência do estado e entrega de resultados. O objetivo é compreender como recuperar um processamento depois de uma interrupção, como controlar duplicatas e por que um deploy de streaming exige mais cuidado que o de uma API sem estado. Usaremos um cluster Flink local com Kafka real, sem criar recursos AWS. Não é um tutorial de implantação do serviço da AWS.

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

## 5. Como evitar que dois workers publiquem ao mesmo tempo?

Em um modelo simplificado com um único consumidor, pressupõe-se processamento ordenado. Em um sistema com vários workers, guardar apenas max(next_offset, offset+1) pode ignorar lacunas: se o offset 2 for confirmado antes do 1, o cursor pode avançar demais. Para cada partição, coordene a propriedade do consumidor e avance somente a fronteira contígua confirmada.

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

## 6. Calculando o efeito do downtime

Considere uma entrada de 2 mil eventos por segundo e uma pausa hipotética de 60 segundos. A fila cresce 120 mil eventos. Se a pausa cair para 18 segundos, a fila adicional será de 36 mil eventos. Isso ilustra matematicamente uma redução de 70%, não reproduz o benchmark da AWS.

Depois da retomada, se a aplicação consegue processar 3 mil eventos por segundo enquanto continuam chegando 2 mil, a capacidade líquida de drenagem é mil eventos por segundo. O backlog de 36 mil levaria aproximadamente 36 segundos para ser recuperado, se as taxas permanecerem constantes. Se a capacidade de consumo não superar a taxa de entrada, a fila não se recupera.

Por isso, meça não apenas o intervalo sem processamento, mas também o tempo até normalizar o atraso, as taxas de consumo, a quantidade de estado restaurado e os efeitos duplicados observados no destino.

## 7. Checklist para um deploy real

Antes de atualizar um job, verifique compatibilidade de serialização, identidades estáveis dos operadores e compatibilidade das fontes e sinks. Confirme a retenção do log: se os eventos necessários ao replay já expiraram, o checkpoint não conseguirá reconstruir o processamento. Prepare um ambiente de teste com tráfego sintético, injete falhas e compare a saída com um conjunto de resultados esperado.

Um rollback não é apenas implantar a versão antiga. Se o novo código modificou o esquema do estado de forma incompatível, a versão antiga talvez não consiga lê-lo. Se já houve efeitos externos, voltar o cursor pode causar duplicações. Planeje migrações de estado, compatibilidade e compensação antes de fazer a troca.

Estude métricas de lag, tempo e tamanho de checkpoints, falhas consecutivas de checkpoint, throughput após a retomada e contadores de deduplicação. Proteja o armazenamento de snapshots, aplique criptografia e controle de acesso, e não registre payloads sensíveis indiscriminadamente.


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

## Referências

- [AWS — anúncio de 14/12/2026](https://aws.amazon.com/about-aws/whats-new/2026/12/managed-flink-reduces-downtime/)
- [Let's Data Science — cobertura de 15/12/2026](https://letsdatascience.com/news/amazon-managed-service-for-apache-flink-cuts-update-downtime-8f1c00ab)
- [Apache Flink — Stateful Stream Processing](https://nightlies.apache.org/flink/flink-docs-stable/docs/concepts/stateful-stream-processing/)
- [Apache Flink — Fault Tolerance](https://nightlies.apache.org/flink/flink-docs-stable/docs/learn-flink/fault_tolerance/)
- [Apache Flink — Savepoints](https://nightlies.apache.org/flink/flink-docs-stable/docs/ops/state/savepoints/)

Os esquemas são originais, conceituais e não representam detalhes internos não divulgados do serviço gerenciado.
