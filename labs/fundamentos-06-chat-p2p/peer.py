import socket, struct, sys, threading, json, os
MAX = 65536
def exact(s,n):
    parts=bytearray()
    while len(parts)<n:
        chunk=s.recv(n-len(parts))
        if not chunk: raise EOFError("connection closed")
        parts.extend(chunk)
    return bytes(parts)
def receive(s):
    n=struct.unpack("!I",exact(s,4))[0]
    if n>MAX: raise ValueError("frame too large")
    return json.loads(exact(s,n))
def send(s,obj):
    b=json.dumps(obj).encode()
    if len(b)>MAX: raise ValueError("frame too large")
    s.sendall(struct.pack("!I",len(b))+b)
def listen(name):
    slots=threading.BoundedSemaphore(16)
    def handle(conn):
        try:
            with conn:
                conn.settimeout(5)
                msg=receive(conn)
                if not isinstance(msg,dict) or not isinstance(msg.get("text"),str):
                    raise ValueError("invalid message")
                print(f"{name} received {msg['text']!r} from {msg.get('from')!r}",flush=True)
                send(conn,{"ack":True})
        except (OSError,ValueError,EOFError) as e:
            print(f"connection closed: {e}",flush=True)
        finally:
            slots.release()
    with socket.create_server(("0.0.0.0",9000)) as server:
        while True:
            conn,_=server.accept()
            # Limita conexões concorrentes e evita crescimento ilimitado de threads.
            if slots.acquire(blocking=False):
                threading.Thread(target=handle,args=(conn,),daemon=True).start()
            else: conn.close()
if __name__=="__main__":
    if sys.argv[1]=="listen": listen(sys.argv[2])
    else:
        with socket.create_connection((sys.argv[2],9000),timeout=3) as s:
            s.settimeout(5)
            send(s,{"from":socket.gethostname(),"text":sys.argv[3]})
            assert receive(s)=={"ack":True}
            print("ACK")
