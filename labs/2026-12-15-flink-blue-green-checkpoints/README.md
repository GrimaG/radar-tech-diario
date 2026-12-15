# Flink real: Kafka, checkpoints e savepoint
> **Validação:** projeto novo, execução Docker end-to-end ainda pendente. Os outputs são esperados, não resultados medidos. Ambiente local, sem credenciais reais.

[Docker Compose](https://docs.docker.com/compose/install/); [Flink Docker](https://nightlies.apache.org/flink/flink-docs-release-1.20/docs/deployment/resource-providers/standalone/docker/), [SQL Client](https://nightlies.apache.org/flink/flink-docs-release-1.20/docs/dev/table/sqlclient/), [connector 3.3.0-1.20](https://central.sonatype.com/artifact/org.apache.flink/flink-sql-connector-kafka/3.3.0-1.20), [savepoints](https://nightlies.apache.org/flink/flink-docs-release-1.20/docs/ops/state/savepoints/). Flink 1.20.1 e Kafka 3.9.1 fixados para demonstrar recuperação, não replicar blue-green gerenciado da AWS Flink 2.2.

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
Esperado: job retorna a RUNNING. Envie alice=5 e confirme total 35, não 65. Se falhar, consulte logs e checkpoint.
3. Upgrade planejado: use ID real, pare com savepoint e copie o caminho retornado.
```bash
docker compose exec jobmanager /opt/flink/bin/flink stop --savepointPath file:///state/savepoints JOB_ID
```
Copie restore.sql.example para restore.sql e substitua o placeholder pelo caminho completo. Execute `docker compose exec jobmanager /opt/flink/bin/sql-client.sh -f /opt/lab/restore.sql`. Envie outro alice=5; esperado total 40. O plano deve ser compatível com o savepoint. Este projeto tem downtime de parada, não prova zero downtime ou HA de JobManager. Timeout Kafka de 120 s precisa exceder checkpoint + recovery, dimensione para produção. Não há métricas medidas. `docker compose down -v` destrói os dados.
