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
