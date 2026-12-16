import socket
from flask import Flask, request, jsonify
import psycopg
app = Flask(__name__)
DSN = "postgresql://lab:local-only@db/lab"

@app.get("/health")
def health():
    try:
        with psycopg.connect(DSN, connect_timeout=2) as db:
            db.execute("SELECT 1")
        return {"status":"ok"}
    except psycopg.Error:
        return {"status":"unavailable"},503

@app.get("/state")
def state():
    # Uma única instrução usa o mesmo snapshot MVCC para saldos e contagem.
    with psycopg.connect(DSN, connect_timeout=2) as db:
        accounts, count = db.execute("""SELECT
            (SELECT jsonb_object_agg(id,balance) FROM accounts),
            (SELECT count(*) FROM transfers WHERE status='applied')""").fetchone()
    return {"accounts":accounts,"applied":count}

@app.post("/transfers")
def transfer():
    d = request.get_json(silent=True) or {}
    if not isinstance(d,dict):
        return {"error":"invalid transfer"},400
    key, src, dst, amount = (d.get(k) for k in ("request_id","source","destination","amount"))
    if not (isinstance(key,str) and 0 < len(key)<=100 and src in ("a","b")
            and dst in ("a","b") and src!=dst and type(amount) is int and 0<amount<=10**9):
        return {"error":"invalid transfer"},400
    try:
        with psycopg.connect(DSN, autocommit=True, connect_timeout=2) as db:
            with db.transaction():
                db.execute("SET LOCAL lock_timeout = '3s'")
                # O índice único serializa retries do mesmo identificador entre réplicas.
                row = db.execute("INSERT INTO transfers VALUES (%s,%s,%s,%s,'pending') ON CONFLICT DO NOTHING RETURNING request_id",
                                 (key,src,dst,amount)).fetchone()
                if not row:
                    old = db.execute("SELECT source,destination,amount,status FROM transfers WHERE request_id=%s",(key,)).fetchone()
                    if old[:3] != (src,dst,amount):
                        return {"error":"idempotency conflict"},409
                    status=old[3]
                else:
                    # Ordem fixa de aquisição: transações em sentidos opostos não invertem locks.
                    balances=dict(db.execute("SELECT id,balance FROM accounts WHERE id IN (%s,%s) ORDER BY id FOR UPDATE",(src,dst)).fetchall())
                    status="applied" if balances[src]>=amount else "rejected"
                    if status=="applied":
                        db.execute("UPDATE accounts SET balance=balance-%s WHERE id=%s",(amount,src))
                        db.execute("UPDATE accounts SET balance=balance+%s WHERE id=%s",(amount,dst))
                    db.execute("UPDATE transfers SET status=%s WHERE request_id=%s",(status,key))
        print(f"worker={socket.gethostname()} key={key} status={status}",flush=True)
        return jsonify(request_id=key,status=status), 200 if status=="applied" else 422
    except psycopg.Error as exc:
        print(f"database error sqlstate={exc.sqlstate}",flush=True)
        return {"error":"retry same request_id"},503

if __name__=="__main__":
    app.run(host="0.0.0.0",port=8000,threaded=True)
