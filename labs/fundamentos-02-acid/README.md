# Transferências concorrentes e idempotentes

> **Status da edição:** laboratório integrado novo, disponibilizado para estudo. A execução Docker end-to-end ainda não foi realizada; os outputs abaixo são esperados, não resultados medidos. Use somente em ambiente local.

Este laboratório atende ACID, concorrência e idempotência. API HTTP com duas instâncias independentes, Nginx como load balancer, PostgreSQL 16 como fonte de verdade, client de teste separado. Não é serviço bancário real. Valores inteiros em centavos; credenciais locais sem uso externo.

Instale [Docker Compose](https://docs.docker.com/compose/install/); [PostgreSQL 16](https://www.postgresql.org/docs/16/transaction-iso.html), [Psycopg](https://www.psycopg.org/psycopg3/docs/), [Flask](https://flask.palletsprojects.com/), [Nginx](https://nginx.org/en/docs/). Docker instala libs via requirements.txt.

## Passo a passo
1. schema.sql estabelece saldo não negativo, identidade da requisição e ledger. compose.yaml inicia banco, dois processos de API e gateway.
2. api.py reserva request_id usando unique constraint, valida fingerprint e usa SELECT FOR UPDATE em ordem determinística nas duas contas; efeitos e resposta compartilham commit. Não use threading.Lock como proteção entre containers.
3. smoke.py dispara 20 requests concorrentes com mesma chave, testa chaves diferentes, conflito e saldo insuficiente. Cada chamada usa HTTP real, não mock.
```bash
docker compose config
docker compose up -d --build
docker compose ps
docker compose run --rm smoke
docker compose logs api1 api2
docker compose exec db psql -U lab -d lab -c 'select * from accounts order by id;'
docker compose exec db psql -U lab -d lab -c 'select * from transfers;'
```
Esperado em instalação limpa: 20 retries de uma transferência de 100 centavos geram uma única alteração; dez requisições distintas de 10 centavos geram dez alterações; a soma permanece 20000. O teste verifica delta, ledger, conflito e rejeição sem débito. Pode repetir sem reset: IDs são únicos; o smoke também transfere valores de volta ao final, exceto se falhar no meio.

## Falhas e trade-offs
Pare api1 e repita smoke; Nginx pode responder 502 transitório na primeira tentativa, então o client faz retry com a mesma chave. Reinicie db e confira durabilidade (volume persistente). Se uma conexão for perdida após commit, a resposta persistida permite repetir sem novo débito. Em READ COMMITTED, o lock e a constraint preservam invariantes; SERIALIZABLE exige retry de toda transação em SQLSTATE 40001. Uma ordem global de locks evita deadlock neste fluxo, mas não em código externo que ignore a ordem. Não há atomicidade entre serviços externos: adote outbox/saga se houver efeitos fora deste banco. Limites: sem auth, TLS ou HA, sem benchmark medido.
```bash
docker compose down -v
```
