# gRPC: server, client e testes independentes

> **Status da edição:** laboratório integrado novo, disponibilizado para estudo. A execução Docker end-to-end ainda não foi realizada; os outputs abaixo são esperados, não resultados medidos. Use somente em ambiente local.

Instale [Docker Compose](https://docs.docker.com/compose/install/). [gRPC Python](https://grpc.io/docs/languages/python/quickstart/), [Protocol Buffers](https://protobuf.dev/). O Dockerfile instala grpcio e grpcio-tools e gera os stubs a partir do orders.proto. Server usa volume persistente; client é processo independente e usa DNS do Compose. O bind é 0.0.0.0 somente dentro do container. Sem TLS neste laboratório local.

1. orders.proto define os quatro tipos de RPC.
2. server.py implementa idempotência transacional e limites de streaming.
3. client.py usa stub gerado e deadline por RPC. test_orders.py inicia server isolado para casos de teste.
```bash
docker compose config
docker compose up -d --build server
docker compose ps
docker compose run --rm client
docker compose logs server
docker compose run --rm tests
docker compose restart server
docker compose run --rm client
```
Esperado: same id: True, quote: 3500, echo: one, echo: two, NOT_FOUND. Os testes não substituem o smoke entre containers. Inspecione o código do server e veja os limites de mensagem, threads e deadline. SQLite serializa writes no volume local; não compartilhe seu arquivo entre hosts, nem trate isso como HA. Produção requer banco externo, TLS, auth, métricas, tracing e testes de carga. `docker compose down -v` apaga o volume.
