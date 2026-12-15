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
