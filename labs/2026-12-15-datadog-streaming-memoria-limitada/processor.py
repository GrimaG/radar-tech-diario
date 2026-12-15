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
    assert counts=={"FAIL":14285,"UNKNOWN":7793,"PASS":77922},counts
