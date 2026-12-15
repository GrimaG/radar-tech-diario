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
