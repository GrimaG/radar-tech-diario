# Streaming gRPC com cursor e sink incremental
> **Validação:** projeto novo, execução Docker end-to-end ainda pendente. Os outputs são esperados, não resultados medidos. Ambiente local, sem credenciais reais.

Instale [Docker Compose](https://docs.docker.com/compose/install/); [gRPC Python](https://grpc.io/docs/languages/python/quickstart/), [Psycopg](https://www.psycopg.org/psycopg3/docs/) e [PostgreSQL](https://www.postgresql.org/docs/16/). O Dockerfile instala as libs fixadas e gera stubs. Projeto inspirado no problema de engenharia, não réplica do código proprietário da Datadog.

1. schema.sql gera 100000 endpoints e tabela de findings. PASS exige evidência positiva explícita; ausência de FAIL não basta.
2. scan.proto define server-streaming. source.py busca páginas por índice, libera conexão antes do yield, gRPC transporta os lotes.
3. processor.py mantém apenas uma página, confirma cada batch em transação SQL e recupera cursor do sink. Advisory lock por run_id impede dois workers simultâneos para o mesmo run. O universo é estático; em produção use snapshot ou watermark para dados mutáveis.
```bash
docker compose config
docker compose up -d --build
docker compose ps
docker compose run --rm processor
docker compose logs source
docker compose exec db psql -U lab -d lab -c "select status,count(*) from findings where run_id='demo' group by status"
docker compose run --rm processor
```
Esperado: 100000 linhas; FAIL 14285, UNKNOWN 7792, PASS 77923. O segundo run não duplica. Compare PAGE_SIZE=100 e PAGE_SIZE=1000 em runs independentes: `docker compose run --rm -e RUN_ID=small -e PAGE_SIZE=100 processor`. O heap medido por tracemalloc não é RSS. Interrompa um run com DELAY=0.1 e repita com o mesmo RUN_ID; o cursor retoma o último batch confirmado. Pare source e observe falha de RPC; reinicie e retome. Não há retry automático, TLS, HA ou benchmark comparável ao artigo original. `docker compose down -v` destrói os dados locais.
