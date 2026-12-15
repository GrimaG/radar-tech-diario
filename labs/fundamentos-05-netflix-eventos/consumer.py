import json
import signal
from confluent_kafka import Consumer
import psycopg

running = True
def stop(*_):
    global running
    running = False
signal.signal(signal.SIGTERM, stop)
signal.signal(signal.SIGINT, stop)
consumer = Consumer({"bootstrap.servers": "kafka:9092", "group.id": "projection-v1",
                     "enable.auto.commit": False, "auto.offset.reset": "earliest"})
consumer.subscribe(["playback.v1"])
try:
    with psycopg.connect("postgresql://lab:local-only@db/lab", autocommit=True) as db:
        while running:
            msg = consumer.poll(1)
            if msg is None:
                continue
            if msg.error():
                raise RuntimeError(msg.error())
            e = json.loads(msg.value())
            # Deduplicação e efeito compartilham a mesma transação.
            with db.transaction():
                row = db.execute("INSERT INTO processed VALUES (%s,%s,%s) ON CONFLICT DO NOTHING RETURNING event_id",
                                 (e["event_id"], e["profile"], e["seconds"])).fetchone()
                if row:
                    db.execute("INSERT INTO projection VALUES (%s,%s) ON CONFLICT(profile) DO UPDATE SET seconds=projection.seconds+EXCLUDED.seconds",
                               (e["profile"], e["seconds"]))
                else:
                    prior = db.execute("SELECT profile, seconds FROM processed WHERE event_id=%s",
                                       (e["event_id"],)).fetchone()
                    if prior != (e["profile"], e["seconds"]):
                        raise ValueError("conflicting event_id: operator intervention required")
            consumer.commit(message=msg, asynchronous=False)
            print(f"partition={msg.partition()} offset={msg.offset()} new={bool(row)}", flush=True)
finally:
    consumer.close()
