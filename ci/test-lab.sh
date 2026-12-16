#!/usr/bin/env bash
# Execucao real de laboratorios em Docker Compose, sem substituir testes por mocks.
set -Eeuo pipefail

if [[ $# -ne 1 ]]; then
  echo "Uso: bash ci/test-lab.sh labs/NOME ou editorial/drafts/labs/NOME" >&2
  exit 2
fi
lab="$1"
case "$lab" in
  labs/*|editorial/drafts/labs/*) ;;
  *) echo "ERRO: diretorio fora das pastas de laboratorios: $lab" >&2; exit 2 ;;
esac
if [[ ! -f "$lab/compose.yaml" || ! -f "$lab/README.md" ]]; then
  echo "ERRO: compose.yaml e README.md sao obrigatorios em $lab" >&2
  exit 2
fi

root="$(pwd)"
logdir="$root/ci-logs/$(basename "$lab")"
mkdir -p "$logdir"
project="radar-$RANDOM-$RANDOM"
cd "$lab"

dc() { docker compose -p "$project" "$@"; }

cleanup() {
  status=$?
  trap - EXIT
  dc ps --all > "$logdir/containers.txt" 2>&1 || true
  dc logs --no-color --timestamps > "$logdir/compose.log" 2>&1 || true
  dc down --volumes --remove-orphans --timeout 10 > "$logdir/cleanup.log" 2>&1 || true
  echo "Status do teste: $status. Logs: ci-logs/$(basename "$lab")"
  exit "$status"
}
trap cleanup EXIT

echo "Validando Compose: $lab"
dc config --quiet
echo "Subindo containers reais e aguardando readiness: $lab"
dc up --detach --build --wait --wait-timeout 360

# Invariantes do pipeline: sucesso exige interacao real entre componentes.
case "$(basename "$lab")" in
  fundamentos-02-acid)
    # Concorrencia entre replicas e idempotencia com Postgres compartilhado.
    dc run --rm smoke
    ;;
  fundamentos-04-sistemas-distribuidos)
    # Testa cliente, gateway Nginx e respostas HTTP dos dois processos.
    dc run --rm client
    dc exec -T worker1 python -c '
import json, urllib.request
nodes = set()
for _ in range(20):
    with urllib.request.urlopen("http://gateway/catalog/book", timeout=5) as response:
        result = json.load(response)
        assert result["sku"] == "book" and result["price_cents"] == 1200
        nodes.add(result["node"])
assert nodes == {"worker1", "worker2"}, nodes
print("PASS: gateway alcancou ambas as replicas", nodes)'
    ;;
  fundamentos-05-netflix-eventos)
    # HTTP -> Kafka real -> consumer independente -> persistencia Postgres.
    dc run --rm smoke
    ;;
  fundamentos-06-chat-p2p)
    # Envio efetivo entre peers em containers separados e ACK bidirecional.
    dc exec -T alice python peer.py send bob ci-alice-para-bob
    dc exec -T bob python peer.py send alice ci-bob-para-alice
    dc logs bob | grep -F ci-alice-para-bob
    dc logs alice | grep -F ci-bob-para-alice
    ;;
  fundamentos-07-grpc)
    # Cliente e servidor via rede; testes de metodos e invariantes.
    dc run --rm client
    dc run --rm tests
    ;;
  2026-12-15-datadog-streaming-memoria-limitada)
    # gRPC streaming -> processor -> 100000 linhas persistidas em Postgres.
    dc run --rm processor
    # Nova execucao com mesmo run_id deve manter os totais via idempotencia.
    dc run --rm processor
    dc exec -T db psql -U lab -d lab -tA -c \
      "SELECT count(*) FROM findings WHERE run_id='demo';" | grep -x 100000
    ;;
  2026-12-15-flink-blue-green-checkpoints)
    # Kafka + JobManager + TaskManager reais, SQL streaming e checkpoint.
    ready=0
    for attempt in $(seq 1 60); do
      if curl --fail --silent --show-error --max-time 5 http://127.0.0.1:8081/taskmanagers \
          | python3 -c 'import json,sys; assert len(json.load(sys.stdin)["taskmanagers"]) >= 1' 2>/dev/null; then
        ready=1
        break
      fi
      sleep 3
    done
    if [[ "$ready" -ne 1 ]]; then echo "ERRO: TaskManager nao ficou pronto" >&2; exit 1; fi

    dc exec -T jobmanager /opt/flink/bin/sql-client.sh -f /opt/lab/job.sql
    printf '%s\n' '{"profile":"alice","seconds":10}' '{"profile":"alice","seconds":20}' '{"profile":"bob","seconds":7}' \
      | dc exec -T kafka /opt/kafka/bin/kafka-console-producer.sh \
        --bootstrap-server kafka:9092 --topic playback.v1

    # Konsumir changelog confirmado; nao aceitar mero startup como prova.
    seen=0
    for attempt in $(seq 1 12); do
      dc exec -T kafka /opt/kafka/bin/kafka-console-consumer.sh \
        --bootstrap-server kafka:9092 --topic totals.v1 --from-beginning \
        --consumer-property isolation.level=read_committed \
        --property print.key=true --timeout-ms 12000 \
        > "$logdir/flink-totals.txt" 2>&1 || true
      if grep -Eq '"total_seconds"[[:space:]]*:[[:space:]]*30([^0-9]|$)' "$logdir/flink-totals.txt" \
         && grep -Eq '"total_seconds"[[:space:]]*:[[:space:]]*7([^0-9]|$)' "$logdir/flink-totals.txt"; then
        seen=1
        break
      fi
      sleep 3
    done
    if [[ "$seen" -ne 1 ]]; then echo "ERRO: agregacoes Kafka nao convergiram" >&2; exit 1; fi

    # Verificar ao menos um checkpoint terminado, sem presumir recovery testado.
    job_id="$(curl --fail --silent http://127.0.0.1:8081/jobs | python3 -c '
import json,sys
jobs=json.load(sys.stdin)["jobs"]
print(next((job["id"] for job in jobs if job["status"] == "RUNNING"), ""))')"
    if [[ -z "$job_id" ]]; then echo "ERRO: job Flink nao esta RUNNING" >&2; exit 1; fi
    checkpoint=0
    for attempt in $(seq 1 40); do
      if curl --fail --silent "http://127.0.0.1:8081/jobs/$job_id/checkpoints" \
           | python3 -c 'import json,sys; assert json.load(sys.stdin)["counts"]["completed"] >= 1' 2>/dev/null; then
        checkpoint=1
        break
      fi
      sleep 3
    done
    if [[ "$checkpoint" -ne 1 ]]; then echo "ERRO: nenhum checkpoint concluido" >&2; exit 1; fi
    ;;
  *)
    # Novos laboratorios fornecem teste E2E proprio. Ausencia reprova, nunca aprova.
    if [[ ! -f ci.sh ]]; then
      echo "ERRO: novo laboratorio exige ci.sh com asserts end-to-end." >&2
      exit 1
    fi
    bash ./ci.sh
    ;;
esac

echo "PASS: teste integrado concluido para $lab"
