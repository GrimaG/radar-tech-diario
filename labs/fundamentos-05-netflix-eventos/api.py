import json
from flask import Flask, request, jsonify
from confluent_kafka import Producer
import psycopg

app = Flask(__name__)
producer = Producer({"bootstrap.servers": "kafka:9092", "enable.idempotence": True,
                     "acks": "all", "delivery.timeout.ms": 8000})
DSN = "postgresql://lab:local-only@db/lab"

@app.get("/health")
def health():
    return {"status": "ok"}

@app.post("/events")
def publish():
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return {"error": "invalid event"}, 400
    event_id, profile, seconds = (data.get(k) for k in ("event_id", "profile", "seconds"))
    if not (isinstance(event_id, str) and 0 < len(event_id) <= 100
            and isinstance(profile, str) and 0 < len(profile) <= 100
            and type(seconds) is int and 0 < seconds <= 3600):
        return {"error": "invalid event"}, 400
    # Um producer por processo; delivery callback pertence à mensagem.
    from threading import Event
    done, errors = Event(), []
    def delivered(err, _msg):
        if err:
            errors.append(str(err))
        done.set()
    try:
        producer.produce("playback.v1", key=profile, value=json.dumps(data),
                         on_delivery=delivered)
    except (BufferError, RuntimeError):
        return {"error": "broker unavailable"}, 503
    import time
    deadline = time.monotonic() + 9
    while not done.is_set() and time.monotonic() < deadline:
        producer.poll(0.1)
    if not done.is_set() or errors:
        return {"error": "delivery uncertain; retry same event_id"}, 503
    return jsonify(event_id=event_id), 202

@app.get("/profiles/<profile>")
def projection(profile):
    with psycopg.connect(DSN) as db:
        row = db.execute("SELECT seconds FROM projection WHERE profile=%s", (profile,)).fetchone()
    return {"seconds": row[0] if row else 0}

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8000, threaded=True)
