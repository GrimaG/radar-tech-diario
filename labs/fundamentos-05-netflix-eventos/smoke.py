import json, time, uuid, urllib.request
base = "http://gateway"
profile = uuid.uuid4().hex
data = json.dumps({"event_id": uuid.uuid4().hex, "profile": profile, "seconds": 1}).encode()
for _ in range(2):
    with urllib.request.urlopen(urllib.request.Request(base+"/events", data=data, headers={"Content-Type":"application/json"}), timeout=15) as r:
        assert r.status == 202
for _ in range(60):
    with urllib.request.urlopen(base+"/profiles/"+profile, timeout=3) as r:
        if json.load(r)["seconds"] == 1:
            break
    time.sleep(0.5)
else:
    raise AssertionError("projection did not converge")
time.sleep(2)
with urllib.request.urlopen(base+"/profiles/"+profile, timeout=3) as r:
    assert json.load(r)["seconds"] == 1
print("projection: +1 (duplicate did not change total)")
