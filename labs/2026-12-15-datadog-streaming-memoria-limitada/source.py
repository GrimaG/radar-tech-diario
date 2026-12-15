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
