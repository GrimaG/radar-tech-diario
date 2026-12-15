---
title: "Como processar milhões de endpoints sem estourar a memória: a arquitetura da Datadog"
description: "Um laboratório de paginação por cursor, streaming, backpressure e classificação de segurança com memória limitada."
category: "Engenharia de Software"
date: "2026-12-15"
minutes: 13
tags: ["Datadog","Streaming","gRPC","SQL","Python","Performance","Segurança"]
cover: "/images/2026-12-15-datadog-streaming-memoria-limitada-cover.svg"
coverAlt: "Processamento em duas fases, fail sets limitados e emissão de PASS apenas com escopo e evidência suficientes."
draft: false
reviewed: false
---


## A notícia e o problema de engenharia

Em 14 de dezembro de 2026, o [blog de engenharia da Datadog](https://www.datadoghq.com/blog/engineering/scaling-api-security-findings-with-streaming-and-bounded-memory/) detalhou uma mudança no processamento de resultados de segurança de APIs. A equipe precisava registrar não apenas violações, mas também avaliações bem-sucedidas. O processamento dessas avaliações passou a utilizar aproximadamente 150 MB de pico tanto para catálogos de 50 mil quanto de dois milhões de endpoints, segundo os experimentos descritos pela empresa. Uma [cobertura externa publicada no mesmo dia](https://reveneau.com/ainews/datadog-api-security-pipeline-streaming-150-mb-bounded-memory) repercute esse resultado, mas não constitui uma reprodução independente do benchmark.

Nesta aula vamos investigar por que guardar uma coleção inteira pode se tornar o gargalo de um sistema, como substituir essa coleção por páginas de tamanho controlado, como preservar o significado de um resultado de segurança e como medir o custo da solução. O laboratório usa PostgreSQL, um server gRPC e um processor independente, sem serviços pagos. Ele é uma implementação didática independente, não uma reprodução do código interno da empresa.

## 1. O que muda quando começamos a registrar sucessos?

Uma API de comércio eletrônico pode ter rotas para consultar pedidos, cadastrar produtos ou autenticar usuários. Um catálogo de endpoints registra essas operações. Uma regra de segurança pode perguntar se determinada rota protegida exige autenticação. O resultado não é necessariamente binário: existe uma terceira possibilidade, a regra não se aplica ao endpoint.

| Endpoint | Regra aplicável? | Violação? | Resultado |
|---|---|---|---|
| GET /health | Não | — | Não aplicável |
| GET /orders | Sim | Não | PASS |
| GET /admin | Sim | Sim | FAIL |

Se há N endpoints e R regras, avaliar toda combinação pode demandar até N × R decisões. Registrar apenas falhas pode produzir poucos registros. Registrar sucessos também aproxima a saída do tamanho do universo avaliado. Não basta adicionar um booleano à resposta: é necessário repensar o fluxo de dados, a capacidade de armazenamento e as definições de correção.

Considere dois milhões de registros de 500 bytes cada. Só os dados brutos ocupariam aproximadamente 1 GB decimal, sem contar objetos da linguagem, índices, buffers e serialização. O exemplo é uma estimativa ilustrativa, não uma medição do sistema da Datadog.

## 2. Streaming não é sinônimo de memória limitada

Streaming significa produzir ou consumir resultados incrementalmente. Em um RPC unary, o cliente recebe uma única resposta. No server streaming, recebe uma sequência de mensagens pela mesma chamada. Isso permite segmentar uma resposta grande, mas não garante por si só memória constante: se o consumidor acumular todas as mensagens em uma lista, o problema retorna.

Uma aproximação para o consumo de memória de aplicação é:

**M = M_base + B × S + Q × P + M_estado**

B é o máximo de elementos por lote, S é o tamanho de cada elemento, Q é a quantidade máxima de mensagens em espera, P é o tamanho de cada mensagem e M_estado representa estruturas auxiliares. Se cada termo é limitado independentemente de N, o pico de memória pode deixar de crescer linearmente com o catálogo. Isso não elimina o custo de percorrer N registros, nem o armazenamento dos resultados.

![Processamento em duas fases, fail sets limitados e emissão de PASS apenas com escopo e evidência suficientes.](/radar-tech-diario/images/2026-12-15-datadog-streaming-memoria-limitada-flow.svg)

*Diagrama original de estudo. Referência conceitual: [documentação ou publicação técnica](https://www.datadoghq.com/blog/engineering/scaling-api-security-findings-with-streaming-and-bounded-memory/). Não é uma figura oficial.*

A arquitetura deve estabelecer limites em todas as fronteiras: consulta ao banco, serialização, fila intermediária, concorrência e persistência. Se o banco fica lento, o produtor deve esperar ou reduzir sua velocidade, em vez de acumular trabalho indefinidamente. Essa propriedade é chamada de backpressure.

## 3. A arquitetura real e o que o laboratório simplifica

O caso da Datadog não usa a paginação SQL deste laboratório: a solução descrita substituiu RPCs unary por streaming de servidor, com blocos de cerca de mil endpoints. O processamento de resultados é realizado em etapas: primeiro são registrados os FAIL e mantidas identificações compactas em uma estrutura limitada por regra; depois são avaliados os candidatos a PASS. Se o limite de falhas de uma regra for atingido e o conjunto ficar incompleto, o sistema não emite PASS para ela naquele ciclo. Esse comportamento conservador evita afirmar conformidade por falta de informação.

Também é importante separar dados fora de escopo de dados desconhecidos: se não há evidência suficiente, não se deve emitir PASS. O laboratório abaixo simplifica a classificação, fornecendo diretamente os indicadores de escopo e violação. Ele demonstra o padrão de memória limitada, não o algoritmo interno da empresa. Consulte a [fonte primária](https://www.datadoghq.com/blog/engineering/scaling-api-security-findings-with-streaming-and-bounded-memory/) para os detalhes.

## 4. Por que paginação por cursor?

Uma consulta com LIMIT 1000 OFFSET 1000000 pode exigir que o banco atravesse muitos registros antes de devolver a página. O custo exato depende do banco, do plano e dos índices. Em vez disso, podemos usar uma chave ordenada:

```sql
SELECT id, scope, violation
FROM endpoints
WHERE id > ?
ORDER BY id
LIMIT ?;
```

O último ID confirmado é o cursor. O índice da chave primária permite ao banco localizar a posição de retomada sem depender do número de páginas anteriores. A ordenação deve ser determinística; se a coluna não for única, use uma chave composta com desempate.

Atenção: a paginação por cursor não cria automaticamente um snapshot consistente. Se os dados forem alterados durante o scan, registros antigos podem mudar depois de serem lidos. Para auditorias que exigem uma visão temporal coerente, considere isolamento de snapshot, uma geração imutável de inventário ou uma estratégia incremental baseada em versões. O laboratório usa dados fixos.

## 6. Tornando o processamento robusto

O projeto recupera o cursor pelo maior endpoint_id persistido para um run_id, sob um advisory lock. Isso pressupõe dados estáticos e páginas completas e ordenadas. Uma implementação mais geral pode manter uma tabela de progresso por tenant, regra e geração do inventário. A transação deve gravar resultados e cursor juntos, com a mesma conexão:

```sql
BEGIN;
-- Inserir ou atualizar os resultados da página
UPDATE scan_progress
SET last_id = :new_cursor
WHERE scan_id = :scan_id
  AND last_id = :expected_cursor;
-- Exigir exatamente uma linha alterada; caso contrário, rollback.
COMMIT;
```

O teste da quantidade de linhas implementa compare-and-set (CAS), impedindo que um worker com cursor desatualizado confirme o progresso de outro. A instrução é pseudocódigo SQL com parâmetros simbólicos; a aplicação deve verificar a contagem e executar rollback se o CAS falhar. Outra abordagem usa lock de linha em um banco com suporte adequado. Se a saída estiver em serviço externo, uma transação local não basta: considere outbox transacional, chaves idempotentes e reconciliação.

Além disso, o esquema do laboratório não remove resultados que se tornaram fora de escopo. Para dados mutáveis, grave uma versão de avaliação, expire resultados de gerações antigas ou represente explicitamente a mudança de aplicabilidade.

## 7. Backpressure e paralelismo

Um produtor rápido pode produzir 20 mil registros por segundo enquanto um consumidor persiste 5 mil. Sem limite, a fila aumenta 15 mil registros por segundo. Em um minuto seriam 900 mil registros pendentes. Uma fila com capacidade finita obriga o produtor a desacelerar quando está cheia.

Se cada worker mantém dois lotes de mil registros e há oito workers, o limite de trabalho em trânsito é aproximadamente 16 mil registros, além de outros buffers. Aumentar workers pode melhorar throughput, mas também aumenta a memória e a pressão sobre o banco. Meça antes de ajustar.

Em gRPC, o controle de fluxo do transporte ajuda a regular mensagens em trânsito. Ele não substitui o controle de filas e o dimensionamento da aplicação. Defina tamanhos máximos de mensagem e de lote com base em bytes, não apenas na quantidade de registros.

## 8. Observabilidade e critérios de aprovação

Meça duração total, registros por segundo, p95 da gravação de lote, pico de RSS, tamanho da fila e falhas de persistência. Um benchmark confiável mantém constantes a versão de runtime, o conjunto de regras e a distribuição dos dados. Use o mesmo ambiente para comparar um baseline que materializa tudo e a implementação paginada. Nunca converta os números do laboratório em uma promessa de desempenho de produção.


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

## Referências

- [Datadog Engineering — artigo original, 14/12/2026](https://www.datadoghq.com/blog/engineering/scaling-api-security-findings-with-streaming-and-bounded-memory/)
- [Reveneau — cobertura externa, 14/12/2026](https://reveneau.com/ainews/datadog-api-security-pipeline-streaming-150-mb-bounded-memory)
- [SQLite — documentação de UPSERT](https://www.sqlite.org/lang_upsert.html)
- [gRPC — controle de fluxo](https://grpc.io/docs/guides/flow-control/)

As figuras são esquemas originais de ensino inspirados no fluxo descrito no artigo técnico; não são diagramas oficiais da Datadog.
