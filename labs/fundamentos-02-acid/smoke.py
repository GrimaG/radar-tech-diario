import json, uuid, time, random, urllib.request, urllib.error
import psycopg
from concurrent.futures import ThreadPoolExecutor
BASE="http://gateway"
def call(path,data=None):
    for i in range(6):
        try:
            req=urllib.request.Request(BASE+path,data=None if data is None else json.dumps(data).encode(),
                headers={"Content-Type":"application/json"})
            with urllib.request.urlopen(req,timeout=10) as r:
                return r.status,json.load(r)
        except urllib.error.HTTPError as e:
            if e.code not in (502,503,504):
                return e.code,json.load(e)
        except OSError:
            pass
        time.sleep(random.uniform(0,min(2,0.1*2**i)))
    raise RuntimeError("service unavailable")
def transfer(k,n,src="a",dst="b"):
    return call("/transfers",{"request_id":k,"source":src,"destination":dst,"amount":n})[0]
def uid(): return uuid.uuid4().hex
_,before=call("/state")
key=uid()
with ThreadPoolExecutor(max_workers=10) as pool:
    assert list(pool.map(lambda _:transfer(key,100),range(20)))==[200]*20
    assert list(pool.map(lambda _:transfer(uid(),10),range(10)))==[200]*10
assert transfer(key,101)==409
assert transfer(uid(),10**9)==422
_,after=call("/state")
assert after["accounts"]["a"]==before["accounts"]["a"]-200
assert after["accounts"]["b"]==before["accounts"]["b"]+200
assert after["applied"]==before["applied"]+11
assert sum(after["accounts"].values())==sum(before["accounts"].values())
assert transfer(uid(),200,"b","a")==200
# Falha real de uma instrução SQL após o débito: a transação deve abortar.
# A conexão independente observa o estado confirmado após o rollback.
dsn="postgresql://lab:local-only@db/lab"
_, baseline=call("/state")
try:
    with psycopg.connect(dsn) as db:
        db.execute("UPDATE accounts SET balance=balance-1 WHERE id='a'")
        db.execute("UPDATE accounts SET balance=-1 WHERE id='b'")
except psycopg.errors.CheckViolation:
    pass
else:
    raise AssertionError("constraint deveria abortar a transação")
assert call("/state")[1] == baseline, "débito parcial sobreviveu ao rollback"
# Dois snapshots READ COMMITTED podem divergir; REPEATABLE READ não.
for isolation, expected_delta in (("READ COMMITTED", 1), ("REPEATABLE READ", 0)):
    with psycopg.connect(dsn) as reader:
        reader.execute("SET TRANSACTION ISOLATION LEVEL " + isolation)
        first=reader.execute("SELECT balance FROM accounts WHERE id='b'").fetchone()[0]
        assert transfer(uid(),1)==200
        second=reader.execute("SELECT balance FROM accounts WHERE id='b'").fetchone()[0]
        assert second-first==expected_delta, (isolation,first,second)
    assert transfer(uid(),1,"b","a")==200
print("PASS: duplicate, contention, conservation, rejection and conflict")
print("PASS: rollback after SQL failure and MVCC isolation snapshots")
