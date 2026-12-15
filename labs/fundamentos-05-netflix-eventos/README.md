# Event-driven playback projection

> **Status da edição:** laboratório integrado novo, disponibilizado para estudo. A execução Docker end-to-end ainda não foi realizada; os outputs abaixo são esperados, não resultados medidos. Use somente em ambiente local.

Arquitetura didática inspirada em pipelines Netflix, não réplica de RDG/Data Mesh. Nginx recebe HTTP e encaminha para API Python; Kafka real entrega eventos particionados por perfil; consumer atualiza uma projeção PostgreSQL. Flink não está incluído nesta etapa: o consumer implementa somente projeção e deduplicação, não checkpoints distribuídos, event-time ou watermarks.

## Instalação e fluxo

Instale [Docker Compose](https://docs.docker.com/compose/install/). Imagens e dependências estão no compose e requirements. [Kafka 3.9](https://kafka.apache.org/39/getting-started/quickstart/), [confluent-kafka](https://docs.confluent.io/platform/current/clients/confluent-kafka-python/html/index.html), [Psycopg](https://www.psycopg.org/psycopg3/docs/), [Flask](https://flask.palletsprojects.com/), [Nginx](https://nginx.org/en/docs/).

1. Leia compose.yaml: kafka inicia, topics provisiona três partitions, db inicializa schema, api/consumer conectam aos serviços, gateway expõe 8080.
2. Leia api.py: a API valida o evento e só responde 202 após confirmação do broker. O cliente controla event_id.
3. Leia consumer.py: a transação grava event_id e incrementa a projeção somente na primeira entrega. O offset só é confirmado depois do commit SQL.
4. Execute em terminais separados:

```bash
docker compose config
docker compose up -d --build
docker compose ps
docker compose logs -f consumer
```
Em outro terminal:
```bash
docker compose run --rm smoke
docker compose exec db psql -U lab -d lab -c 'select * from projection;'
docker compose exec kafka /opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server kafka:9092 --describe --group projection-v1
```
Esperado: smoke confirma soma +1 apesar de duas entregas. Kafka pode mostrar dois offsets consumidos; banco tem uma alteração lógica.
5. Falha parcial: pare consumer, envie eventos com smoke (não use smoke enquanto consumer parado, pois ele espera a projeção), use curl abaixo, depois reinicie:
```bash
docker compose stop consumer
curl -i -X POST http://localhost:8080/events -H 'Content-Type: application/json' -d '{"event_id":"failure-demo","profile":"demo","seconds":15}'
docker compose start consumer
docker compose logs -f consumer
```
Repita o mesmo curl; o total só cresce uma vez por event_id. Para replay controlado, pare consumer e use outro consumer group com uma tabela de projeção separada; resetar somente offsets sem limpar a deduplicação não reconstrói a projeção.
6. `docker compose down -v` remove dados locais (destrutivo).

## Trade-offs

At-least-once no transporte, efeito idempotente no banco; não é exactly-once global. Uma falha entre commit e offset provoca redelivery segura. Uma resposta HTTP perdida pode gerar nova publicação; reutilize event_id. Eventos conflitantes com mesmo ID são erro de contrato (o exemplo não implementa DLQ); em produção valide fingerprint antes de aceitar e use uma outbox se a API também alterar estado transacional. Um único broker não prova HA; use múltiplos brokers e replicação em produção. Observe consumer lag, erros e latência de commit; não há benchmark medido.
