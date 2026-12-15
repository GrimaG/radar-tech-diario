# Bounded-memory gRPC scanner

## Laboratório prático — streaming gRPC e PostgreSQL

> **Validação:** arquivos correspondem ao projeto no GitHub. Execução Docker end-to-end ainda não realizada; outputs esperados, não medidos.

O banco inicializa 100000 endpoints com evidência sintética. O serviço source lê páginas ordenadas por ID de até 1000 registros e as envia por server streaming gRPC na porta 50051. O processor é um client independente que persiste findings por run_id em PostgreSQL, uma página por transação. O advisory lock limita a execução a um processor por run_id. Não é uma reprodução da implementação interna da Datadog.

```text
db (endpoints)
  -> source (consulta SQL limitada + gRPC server streaming)
  -> processor (client, classificação, uma página por vez)
  -> db (findings e cursor recuperável)
```

### Ambiente e instalação

Instale [Docker](https://docs.docker.com/get-docker/), [Compose](https://docs.docker.com/compose/install/) e [Git](https://git-scm.com/downloads). O build fornece Python e instala [grpcio 1.76.0](https://pypi.org/project/grpcio/1.76.0/), [grpcio-tools 1.76.0](https://pypi.org/project/grpcio-tools/1.76.0/) e [Psycopg 3.2.6](https://www.psycopg.org/psycopg3/docs/). Consulte [PostgreSQL 16](https://www.postgresql.org/docs/16/) e [gRPC Python](https://grpc.io/docs/languages/python/quickstart/). tracemalloc e time são módulos padrão.

[Projeto completo no GitHub](https://github.com/GrimaG/radar-tech-diario/tree/main/labs/2026-12-15-datadog-streaming-memoria-limitada/)

```bash
git clone https://github.com/GrimaG/radar-tech-diario.git
cd radar-tech-diario/labs/2026-12-15-datadog-streaming-memoria-limitada/
```

### Infraestrutura, contrato e código

O Compose inicializa PostgreSQL e espera readiness antes de executar source e processor. O Dockerfile gera stubs a partir de scan.proto. A prioridade na classificação sintética é FAIL antes de UNKNOWN; PASS exige evidência positiva, não mera ausência de FAIL.

### `compose.yaml`

```yaml
services:
  db:
    image: postgres:16-alpine
    environment: {POSTGRES_USER: lab, POSTGRES_PASSWORD: local-only, POSTGRES_DB: lab}
    volumes:
      - db-data:/var/lib/postgresql/data
      - ./schema.sql:/docker-entrypoint-initdb.d/01-schema.sql:ro
    healthcheck:
      test: ["CMD-SHELL","pg_isready -U lab -d lab"]
      interval: 3s
      timeout: 3s
      retries: 30
  source:
    build: .
    command: ["python","source.py"]
    depends_on:
      db: {condition: service_healthy}
    healthcheck:
      test: ["CMD","python","-c","import grpc; grpc.channel_ready_future(grpc.insecure_channel('localhost:50051')).result(timeout=2)"]
      interval: 3s
      timeout: 4s
      retries: 20
  processor:
    build: .
    command: ["python","processor.py"]
    environment: {RUN_ID: demo, PAGE_SIZE: "500"}
    profiles: ["tools"]
    depends_on:
      db: {condition: service_healthy}
      source: {condition: service_healthy}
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
RUN python -m grpc_tools.protoc -I. --python_out=. --grpc_python_out=. scan.proto
```

### `requirements.txt`

```text
grpcio==1.76.0
grpcio-tools==1.76.0
psycopg[binary]==3.2.6
```

### `schema.sql`

```sql
CREATE TABLE endpoints(id bigint PRIMARY KEY,evidence text NOT NULL);
INSERT INTO endpoints SELECT i, CASE WHEN i%7=0 THEN 'FAIL' WHEN i%11=0 THEN 'UNKNOWN' ELSE 'PASS' END FROM generate_series(1,100000) i;
CREATE TABLE findings(run_id text NOT NULL,endpoint_id bigint NOT NULL,status text NOT NULL CHECK(status IN ('PASS','FAIL','UNKNOWN')),PRIMARY KEY(run_id,endpoint_id));
```

### `scan.proto`

```protobuf
syntax = "proto3";
package scan;
service Scanner { rpc Read (Request) returns (stream Page); }
message Request { int64 cursor=1; uint32 page_size=2; }
message Endpoint { int64 id=1; string evidence=2; }
message Page { repeated Endpoint endpoints=1; int64 next_cursor=2; }
```

### `source.py`

```python
from concurrent.futures import ThreadPoolExecutor
import grpc,psycopg
import scan_pb2 as pb
import scan_pb2_grpc as rpc
DSN="postgresql://lab:local-only@db/lab"
class Scanner(rpc.ScannerServicer):
    def Read(self,req,context):
        if not 1<=req.page_size<=1000 or req.cursor<0:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT,"invalid cursor or page size")
        cursor=req.cursor
        while context.is_active():
            # Paginação por índice; a conexão é liberada antes de transmitir.
            with psycopg.connect(DSN) as db:
                rows=db.execute("SELECT id,evidence FROM endpoints WHERE id>%s ORDER BY id LIMIT %s",(cursor,req.page_size)).fetchall()
            if not rows: return
            cursor=rows[-1][0]
            yield pb.Page(endpoints=[pb.Endpoint(id=i,evidence=e) for i,e in rows],next_cursor=cursor)
            print("cursor",cursor)
server=grpc.server(ThreadPoolExecutor(max_workers=4),maximum_concurrent_rpcs=4)
rpc.add_ScannerServicer_to_server(Scanner(),server)
if not server.add_insecure_port("0.0.0.0:50051"): raise RuntimeError("bind")
server.start()
server.wait_for_termination()
```

### `processor.py`

```python
import os,time,tracemalloc
import grpc,psycopg
import scan_pb2 as pb
import scan_pb2_grpc as rpc
run=os.getenv("RUN_ID","demo")
size=int(os.getenv("PAGE_SIZE","500"))
delay=float(os.getenv("DELAY","0"))
tracemalloc.start()
t0=time.monotonic()
with psycopg.connect("postgresql://lab:local-only@db/lab",autocommit=True) as db,grpc.insecure_channel("source:50051") as channel:
    # O lock por sessão impede dois processors no mesmo run_id.
    db.execute("SELECT pg_advisory_lock(hashtextextended(%s,0))",(run,))
    cursor=db.execute("SELECT coalesce(max(endpoint_id),0) FROM findings WHERE run_id=%s",(run,)).fetchone()[0]
    for page in rpc.ScannerStub(channel).Read(pb.Request(cursor=cursor,page_size=size),timeout=600):
        if not page.endpoints or page.next_cursor!=page.endpoints[-1].id: raise RuntimeError("invalid page")
        rows=[]
        for e in page.endpoints:
            if e.id<=cursor: raise RuntimeError("unordered page")
            cursor=e.id
            rows.append((run,e.id,e.evidence if e.evidence in ("PASS","FAIL") else "UNKNOWN"))
        with db.transaction():
            with db.cursor() as cur:
                cur.executemany("INSERT INTO findings VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",rows)
        if delay: time.sleep(delay)
    counts=dict(db.execute("SELECT status,count(*) FROM findings WHERE run_id=%s GROUP BY status",(run,)).fetchall())
    print(counts,"heap_peak_bytes",tracemalloc.get_traced_memory()[1],"seconds",time.monotonic()-t0)
    assert counts=={"FAIL":14285,"UNKNOWN":7792,"PASS":77923},counts
```

### Execute e observe em terminais separados

Terminal A:

```bash
docker compose config
docker compose up -d --build db source
docker compose ps
docker compose logs -f source
```

Terminal B:

```bash
docker compose run --rm processor
docker compose exec db psql -U lab -d lab -c "SELECT status,count(*) FROM findings WHERE run_id='demo' GROUP BY status;"
```

Esperado: FAIL=14285, UNKNOWN=7792 e PASS=77923, total 100000. O processor imprime também heap_peak_bytes e seconds; esses valores dependem do ambiente. O source imprime os cursores. Repetir o mesmo run_id retoma o maior ID já persistido e não deve criar duplicatas.

Compare page sizes usando runs independentes:

```bash
docker compose run --rm -e RUN_ID=small -e PAGE_SIZE=100 processor
docker compose run --rm -e RUN_ID=large -e PAGE_SIZE=1000 processor
```

O limite de página restringe a quantidade de elementos por lote, mas tracemalloc não mede RSS nem buffers nativos de gRPC/libpq. Compare as medições sem prometer memória constante de todo o sistema. O projeto não implementa o algoritmo de fail sets da Datadog.

### Falha e recuperação

Inicie um run novo com atraso artificial:

```bash
docker compose run --rm -e RUN_ID=recovery -e DELAY=0.1 processor
```

Em outro terminal, enquanto o run está ativo, pare source com `docker compose stop source`. O RPC deve falhar; não há retry automático. Consulte o progresso já persistido:

```bash
docker compose exec db psql -U lab -d lab -c "SELECT count(*),max(endpoint_id) FROM findings WHERE run_id='recovery';"
docker compose start source
docker compose ps
docker compose run --rm -e RUN_ID=recovery processor
```

Após readiness e conclusão, o mesmo run deve apresentar os três totais esperados, sem duplicação. As páginas são transações completas; a retomada usa dados persistidos e pressupõe inventário imutável. Para observar pressão do consumidor, compare DELAY e PAGE_SIZE, lembrando que o controle de fluxo HTTP/2 e os buffers gRPC podem permitir prefetch. O projeto não mede RSS, não implementa TLS nem HA e não comprova o benchmark original.

Encerre com `docker compose down`; `docker compose down -v` apaga o banco local.

## Exercícios

- Compare PAGE_SIZE=100, 500 e 1000 com runs independentes e registre heap, RSS e duração.
- Interrompa o processor durante gravação e verifique recuperação a partir da última página persistida.
- Adicione uma geração de inventário para permitir scans de dados mutáveis.
- Implemente métricas de latência de lote e limites explícitos de bytes em trânsito.

