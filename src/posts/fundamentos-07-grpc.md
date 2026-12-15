---
title: "gRPC na prática: do Protocol Buffers a um microserviço de pedidos"
description: "Construa um projeto completo com os quatro tipos de RPC, SQLite, idempotência, deadlines, status codes e testes de integração."
category: "Fundamentos"
date: "2026-12-15"
minutes: 22
tags: ["gRPC","Protocol Buffers","HTTP/2","Python","Microserviços","Streaming","APIs","Idempotência","Sistemas Distribuídos"]
cover: "/images/fundamentos-07-grpc-cover.svg"
coverAlt: "Contrato proto, código gerado, client stub, server e persistência."
foundationOrder: 7
draft: false
reviewed: false
---


## 1. Por que gRPC?

Imagine um checkout que consulta estoque, cria pedidos e calcula preços em serviços separados. Em REST, normalmente você envia JSON para um recurso HTTP e interpreta a resposta. Em gRPC, o contrato descreve métodos e mensagens, e ferramentas geram tipos e stubs (objetos que encapsulam a chamada remota) para o client e o server. A chamada parece local no código, mas continua sujeita a falhas de rede, deadlines, concorrência e perda de respostas.

RPC significa Remote Procedure Call. gRPC é um framework de RPC que normalmente usa Protocol Buffers (Protobuf) e HTTP/2. Protobuf define um schema e uma representação binária compacta. HTTP/2 transporta múltiplos streams lógicos por conexão, reduzindo a necessidade de abrir conexões para cada chamada. Isso não elimina congestionamento de rede, filas internas nem a necessidade de medir latência. gRPC não é automaticamente mais rápido que toda API REST; payload, compressão, linguagem e infraestrutura influenciam.

Ao final, você terá um serviço de pedidos acessível por cinco métodos, com os quatro estilos de RPC, persistência local, deduplicação de criação e testes reais de integração através do transporte gRPC. Pré-requisitos recomendados: [concorrência](/radar-tech-diario/artigos/fundamentos-01-concorrencia/), [ACID](/radar-tech-diario/artigos/fundamentos-02-acid/) e [idempotência](/radar-tech-diario/artigos/fundamentos-03-idempotencia/).

![Contrato proto, código gerado, client stub, server e persistência.](/radar-tech-diario/images/fundamentos-07-grpc-flow.svg)

*Diagrama original de estudo. Referência conceitual: [documentação ou publicação técnica](https://grpc.io/docs/what-is-grpc/core-concepts/). Não é uma figura oficial.*

## 2. Como funciona por dentro

O arquivo .proto é uma Interface Definition Language (IDL). O compilador gera classes para mensagens e o plugin gRPC gera stubs e a interface de implementação. O client serializa uma mensagem, envia uma chamada identificada pelo serviço e método, o server desserializa, executa a implementação e devolve mensagens e um status code. O path de uma chamada neste projeto é /orders.v1.OrderService/CreateOrder.

Cada mensagem gRPC tem um prefixo de cinco bytes (um indicador de compressão e quatro bytes de tamanho em ordem de rede), seguido do payload. O transporte HTTP/2 pode dividir uma mensagem em vários frames; o framing gRPC permite reconstruí-la. Metadata transporta informações auxiliares, como tokens de autenticação e contexto de tracing. O status final normalmente é transportado em trailers. Protobuf usa números de campo e wire types; nomes de campos não são repetidos em cada mensagem binária.

Por exemplo, uma mensagem com campo int32 número 1 igual a 150 pode ser codificada nos bytes hexadecimais 08 96 01: o primeiro byte identifica o campo e seu wire type; os demais formam um varint. Valores pequenos podem ocupar poucos bytes. Campos string têm comprimento prefixado. Não reutilize números de campos removidos; marque-os como reserved e preserve compatibilidade entre versões.

## 3. Os quatro tipos de RPC

| Tipo | Client envia | Server devolve | Uso |
|---|---|---|---|
| Unary | Uma mensagem | Uma mensagem | Criar ou consultar pedido |
| Server streaming | Uma mensagem | Várias mensagens | Exportar resultados |
| Client streaming | Várias mensagens | Uma mensagem | Calcular total incremental |
| Bidirectional streaming | Várias mensagens | Várias mensagens | Sessões interativas |

A ordem das mensagens é preservada dentro de cada stream; não existe uma ordem global entre RPCs diferentes. Streaming permite processar incrementalmente, mas ainda precisa de limites. O flow control de HTTP/2 e gRPC não impede sozinho que sua aplicação acumule objetos em uma fila ilimitada.

## 9. Deadlines, retries e status codes

Uma chamada remota deve ter orçamento de tempo. Imagine um endpoint com deadline de 800 ms: se consumir 300 ms antes de chamar outro serviço, restam aproximadamente 500 ms para o restante, incluindo overhead. Propague o orçamento restante usando context.time_remaining() quando fizer chamadas downstream; observe cancelamento em operações longas. Não assuma que o cancelamento desfaz um commit já realizado.

| Status | Significado neste contexto | Decisão |
|---|---|---|
| INVALID_ARGUMENT | Payload inválido | Corrigir entrada |
| NOT_FOUND | Recurso ausente | Tratar ausência |
| ALREADY_EXISTS | Chave vinculada a outros dados | Não repetir sem corrigir |
| UNAVAILABLE | Dependência temporariamente indisponível | Retry limitado se seguro |
| DEADLINE_EXCEEDED | Tempo expirou | Resultado da escrita pode ser desconhecido |
| RESOURCE_EXHAUSTED | Limite atingido | Reduzir carga ou aguardar |
| INTERNAL / UNKNOWN | Falha inesperada | Investigar logs e traces |

Retries precisam de exponential backoff, jitter, limite de tentativas e deadline total. O gRPC suporta políticas de retry por service config; não habilite indiscriminadamente retries de operações mutáveis. A implementação do projeto protege CreateOrder por request_id, mas não simula a perda de resposta nem configura retry automático. Em produção, preserve a chave entre tentativas e valide o comportamento dos intermediários. Veja [Retry](https://grpc.io/docs/guides/retry/) e [Deadlines](https://grpc.io/docs/guides/deadlines/).

## 10. Segurança, observabilidade e deploy

O laboratório usa insecure_channel e add_insecure_port apenas em 127.0.0.1. Para tráfego real, use TLS com certificados verificados (ou mTLS para identidade entre serviços), credenciais apropriadas, autenticação e autorização por método, isolamento por tenant e limites de mensagem e concorrência. Não desabilite a verificação de certificado para contornar erros. Consulte [Authentication](https://grpc.io/docs/guides/auth/).

Adicione interceptors para métricas e tracing. Registre método, status, latência e quantidade de mensagens; não registre payloads sensíveis ou request_id como label de alta cardinalidade. Monitore p95/p99, RPCs ativos, deadlines expirados, tamanho de mensagens, uso do pool, locks no banco e retries. Em Kubernetes, configure health checking, graceful shutdown e load balancing compatível com HTTP/2. Uma conexão persistente pode distribuir chamadas de forma diferente de requisições HTTP/1.1; avalie o comportamento do proxy e do resolver.

gRPC não é a mesma coisa que Kafka: RPC normalmente conecta serviços durante a chamada; um broker persistente desacopla produtores e consumidores e permite replay. REST costuma ser conveniente para APIs públicas e browsers; gRPC-Web ou um gateway pode ser necessário para clients de navegador. Compare requisitos de streaming, interoperabilidade, caching, facilidade de debugging e contratos.


## Laboratório prático

> **Validação:** código correspondente ao projeto no GitHub. Execução Docker end-to-end ainda não realizada; outputs esperados, não medidos.

O client é um container independente que resolve server:50051 pelo DNS do Compose. O server registra OrderService, usa SQLite persistente no volume orders e oferece os quatro estilos RPC. O Dockerfile gera os stubs durante o build. O container tests roda testes próprios com server isolado; não substitui o client real pela rede.

### Ambiente e instalação

Instale [Docker](https://docs.docker.com/get-docker/), [Compose](https://docs.docker.com/compose/install/) e [Git](https://git-scm.com/downloads). O Dockerfile fornece Python 3.12 e instala [grpcio 1.76.0](https://pypi.org/project/grpcio/1.76.0/) e [grpcio-tools 1.76.0](https://pypi.org/project/grpcio-tools/1.76.0/); Protobuf é dependência transitiva. Veja [gRPC Python](https://grpc.io/docs/languages/python/quickstart/) e [Protobuf](https://protobuf.dev/). sqlite3, uuid e unittest são padrão.

[Projeto completo](https://github.com/GrimaG/radar-tech-diario/tree/main/labs/fundamentos-07-grpc/)

```bash
git clone https://github.com/GrimaG/radar-tech-diario.git
cd radar-tech-diario/labs/fundamentos-07-grpc/
```

### Infraestrutura e arquivos do projeto

### `compose.yaml`

```yaml
services:
  server:
    build: .
    command: ["python","server.py"]
    environment: {BIND: "0.0.0.0:50051", DB_PATH: "/data/orders.db"}
    volumes: [orders:/data]
    healthcheck:
      test: ["CMD","python","-c","import grpc; grpc.channel_ready_future(grpc.insecure_channel('localhost:50051')).result(timeout=2)"]
      interval: 3s
      timeout: 4s
      retries: 20
  client:
    build: .
    command: ["python","client.py"]
    environment: {GRPC_TARGET: "server:50051"}
    profiles: ["tools"]
    depends_on:
      server: {condition: service_healthy}
  tests:
    build: .
    command: ["python","-m","unittest","-v","test_orders"]
    profiles: ["tools"]
volumes:
  orders:
```

### `Dockerfile`

```dockerfile
FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN python -m grpc_tools.protoc -I. --python_out=. --grpc_python_out=. orders.proto
```

### `requirements.txt`

```text
grpcio==1.76.0
grpcio-tools==1.76.0
```

### `orders.proto`

```protobuf
syntax = "proto3";
package orders.v1;

service OrderService {
  rpc CreateOrder(CreateOrderRequest) returns (Order);
  rpc GetOrder(GetOrderRequest) returns (Order);
  rpc ListOrders(ListOrdersRequest) returns (stream Order);
  rpc Quote(stream QuoteItem) returns (QuoteResponse);
  rpc Echo(stream EchoMessage) returns (stream EchoMessage);
}

message CreateOrderRequest {
  string request_id = 1;
  string sku = 2;
  int32 quantity = 3;
}
message Order {
  string id = 1;
  string sku = 2;
  int32 quantity = 3;
}
message GetOrderRequest { string id = 1; }
message ListOrdersRequest { uint32 limit = 1; }
message QuoteItem { int32 quantity = 1; int64 unit_price_cents = 2; }
message QuoteResponse { int64 total_cents = 1; }
message EchoMessage { string text = 1; }
```

### `server.py`

```python
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import sqlite3
import uuid

import grpc
import orders_pb2 as pb
import orders_pb2_grpc as rpc

def connect(path):
    return sqlite3.connect(path, timeout=3, isolation_level=None)

def init(path):
    with closing(connect(path)) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS orders (
            id TEXT PRIMARY KEY,
            request_id TEXT NOT NULL UNIQUE,
            sku TEXT NOT NULL,
            quantity INTEGER NOT NULL CHECK(quantity > 0)
        )""")

def to_order(row):
    return pb.Order(id=row[0], sku=row[1], quantity=row[2])

class Orders(rpc.OrderServiceServicer):
    def __init__(self, path):
        self.path = path

    def CreateOrder(self, request, context):
        if (not request.request_id or len(request.request_id) > 128
                or not request.sku.strip() or len(request.sku) > 128
                or not 1 <= request.quantity <= 1000):
            context.abort(grpc.StatusCode.INVALID_ARGUMENT,
                          "invalid request_id, sku or quantity")
        try:
            with closing(connect(self.path)) as db:
                db.execute("BEGIN IMMEDIATE")
                try:
                    row = db.execute(
                        "SELECT id,sku,quantity FROM orders WHERE request_id=?",
                        (request.request_id,)).fetchone()
                    if row:
                        if row[1:] != (request.sku, request.quantity):
                            context.abort(grpc.StatusCode.ALREADY_EXISTS,
                                          "request_id used with different payload")
                    else:
                        row = (str(uuid.uuid4()), request.sku, request.quantity)
                        db.execute(
                            "INSERT INTO orders(id,request_id,sku,quantity) "
                            "VALUES(?,?,?,?)",
                            (row[0], request.request_id, row[1], row[2]))
                    db.commit()
                    return to_order(row)
                except BaseException:
                    db.rollback()
                    raise
        except sqlite3.OperationalError as exc:
            if (getattr(exc, "sqlite_errorcode", 0) & 255) in (
                    sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                context.abort(grpc.StatusCode.UNAVAILABLE, "database busy")
            raise

    def GetOrder(self, request, context):
        with closing(connect(self.path)) as db:
            row = db.execute(
                "SELECT id,sku,quantity FROM orders WHERE id=?",
                (request.id,)).fetchone()
        if row is None:
            context.abort(grpc.StatusCode.NOT_FOUND, "order not found")
        return to_order(row)

    def ListOrders(self, request, context):
        limit = request.limit or 20
        if limit > 100:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "limit > 100")
        with closing(connect(self.path)) as db:
            rows = db.execute(
                "SELECT id,sku,quantity FROM orders ORDER BY id LIMIT ?",
                (limit,)).fetchall()
        for row in rows:
            if not context.is_active():
                return
            yield to_order(row)

    def Quote(self, request_iterator, context):
        total = 0
        for index, item in enumerate(request_iterator):
            if index >= 1000:
                context.abort(grpc.StatusCode.RESOURCE_EXHAUSTED, "too many items")
            if not (1 <= item.quantity <= 1000
                    and 0 <= item.unit_price_cents <= 1_000_000):
                context.abort(grpc.StatusCode.INVALID_ARGUMENT, "invalid item")
            total += item.quantity * item.unit_price_cents
        return pb.QuoteResponse(total_cents=total)

    def Echo(self, request_iterator, context):
        for index, item in enumerate(request_iterator):
            if index >= 100 or len(item.text) > 4096:
                context.abort(grpc.StatusCode.RESOURCE_EXHAUSTED, "stream limit")
            if not context.is_active():
                return
            yield pb.EchoMessage(text=item.text)

def start(path, address="127.0.0.1:50051"):
    init(path)
    server = grpc.server(ThreadPoolExecutor(max_workers=8),
                         maximum_concurrent_rpcs=8,
                         options=[("grpc.max_receive_message_length", 65536)])
    rpc.add_OrderServiceServicer_to_server(Orders(path), server)
    port = server.add_insecure_port(address)
    if not port:
        raise RuntimeError("could not bind")
    server.start()
    return server, port

if __name__ == "__main__":
    import os
    server, port = start(os.getenv("DB_PATH", "orders.db"), os.getenv("BIND", "127.0.0.1:50051"))
    print(f"Listening on port {port}", flush=True)
    try:
        server.wait_for_termination()
    except KeyboardInterrupt:
        server.stop(2).wait()
```

### `client.py`

```python
import os
import uuid
import grpc
import orders_pb2 as pb
import orders_pb2_grpc as rpc

with grpc.insecure_channel(os.getenv("GRPC_TARGET", "127.0.0.1:50051")) as channel:
    grpc.channel_ready_future(channel).result(timeout=5)
    stub = rpc.OrderServiceStub(channel)
    request = pb.CreateOrderRequest(
        request_id=str(uuid.uuid4()), sku="BOOK", quantity=2)
    order = stub.CreateOrder(request, timeout=5)
    repeated = stub.CreateOrder(request, timeout=5)
    assert order == repeated
    print("same id:", order.id == repeated.id)
    print("get:", stub.GetOrder(
        pb.GetOrderRequest(id=order.id), timeout=5).sku)
    for item in stub.ListOrders(pb.ListOrdersRequest(limit=10), timeout=5):
        print("order:", item.id, item.sku, item.quantity)
    quote = stub.Quote(iter([
        pb.QuoteItem(quantity=2, unit_price_cents=1500),
        pb.QuoteItem(quantity=1, unit_price_cents=500),
    ]), timeout=5)
    print("quote:", quote.total_cents)
    for item in stub.Echo(
            (pb.EchoMessage(text=s) for s in ["one","two"]), timeout=5):
        print("echo:", item.text)
    try:
        stub.GetOrder(pb.GetOrderRequest(id="missing"), timeout=5)
    except grpc.RpcError as exc:
        print("error:", exc.code().name)
```

### `test_orders.py`

```python
import unittest
from concurrent.futures import ThreadPoolExecutor
from tempfile import TemporaryDirectory
from pathlib import Path
from contextlib import closing
import sqlite3
import grpc
import orders_pb2 as pb
import orders_pb2_grpc as rpc
from server import start

class Integration(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "orders.db"
        self.server, port = start(self.path, "127.0.0.1:0")
        self.addCleanup(lambda: self.server.stop(0).wait())
        self.channel = grpc.insecure_channel(f"127.0.0.1:{port}")
        self.addCleanup(self.channel.close)
        grpc.channel_ready_future(self.channel).result(timeout=5)
        self.stub = rpc.OrderServiceStub(self.channel)

    def test_concurrent_retry(self):
        request = pb.CreateOrderRequest(request_id="same", sku="BOOK", quantity=2)
        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(
                lambda _: self.stub.CreateOrder(request, timeout=5), range(4)))
        self.assertEqual(len({x.id for x in results}), 1)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM orders").fetchone()[0], 1)
        with self.assertRaises(grpc.RpcError) as e:
            self.stub.CreateOrder(pb.CreateOrderRequest(
                request_id="same", sku="OTHER", quantity=2), timeout=5)
        self.assertEqual(e.exception.code(), grpc.StatusCode.ALREADY_EXISTS)

    def test_status_and_streams(self):
        with self.assertRaises(grpc.RpcError) as e:
            self.stub.GetOrder(pb.GetOrderRequest(id="missing"), timeout=5)
        self.assertEqual(e.exception.code(), grpc.StatusCode.NOT_FOUND)
        with self.assertRaises(grpc.RpcError) as e:
            self.stub.CreateOrder(pb.CreateOrderRequest(), timeout=5)
        self.assertEqual(e.exception.code(), grpc.StatusCode.INVALID_ARGUMENT)
        o = self.stub.CreateOrder(pb.CreateOrderRequest(
            request_id="k", sku="A", quantity=1), timeout=5)
        self.assertEqual(self.stub.GetOrder(pb.GetOrderRequest(id=o.id), timeout=5), o)
        self.assertEqual(list(self.stub.ListOrders(
            pb.ListOrdersRequest(limit=5), timeout=5)), [o])
        self.assertEqual(self.stub.Quote(iter([
            pb.QuoteItem(quantity=2, unit_price_cents=300)
        ]), timeout=5).total_cents, 600)
        self.assertEqual([m.text for m in self.stub.Echo(
            iter([pb.EchoMessage(text="a"), pb.EchoMessage(text="b")]),
            timeout=5)], ["a", "b"])

if __name__ == "__main__":
    unittest.main()
```

### Execução, outputs e falhas

Terminal A:
```bash
docker compose config
docker compose up -d --build server
docker compose ps
docker compose logs -f server
```
Terminal B:
```bash
docker compose run --rm client
docker compose run --rm tests
```
O client chama CreateOrder duas vezes com a mesma chave, GetOrder, ListOrders, Quote e Echo; a última chamada GetOrder usa ID inexistente. Saídas esperadas: same id: True, get: BOOK, quote: 3500, echo: one, echo: two, error: NOT_FOUND. Os IDs são gerados por UUID e variam. Os testes isolados verificam comportamento adicional. Reinicie o server (`docker compose restart server`), aguarde readiness e rode o client novamente: o volume deve manter os pedidos, embora o client gere uma chave nova a cada execução. SQLite é válido para este processo único de persistência, não para um cluster de bancos compartilhando arquivo. A rede local usa gRPC sem TLS; produção exige auth, TLS, métricas e tracing. `docker compose down` preserva o volume; `docker compose down -v` apaga os dados.

## Exercícios

- Reexecute o client com o mesmo request_id em processos separados e confirme que o pedido não duplica.
- Provoque deadline em uma chamada lenta e observe DEADLINE_EXCEEDED.
- Teste incompatibilidade de payload para a mesma chave.
- Adicione TLS e autenticação, ou implemente um client Java com o mesmo contrato.

## Referências oficiais

- [gRPC — conceitos e ciclo de vida](https://grpc.io/docs/what-is-grpc/core-concepts/)
- [gRPC — tutorial Python](https://grpc.io/docs/languages/python/basics/)
- [Protobuf — guia proto3](https://protobuf.dev/programming-guides/proto3/)
- [gRPC — status codes](https://grpc.io/docs/guides/status-codes/)
- [gRPC — flow control](https://grpc.io/docs/guides/flow-control/)
- [gRPC — service config](https://grpc.io/docs/guides/service-config/)
- [SQLite — transações](https://www.sqlite.org/lang_transaction.html)

Figuras: reconstruções conceituais originais a partir de [gRPC Introduction](https://grpc.io/docs/what-is-grpc/introduction/) e [Core concepts — RPC life cycle](https://grpc.io/docs/what-is-grpc/core-concepts/). A primeira figura inclui o SQLite específico do laboratório; não é uma figura oficial do gRPC.
