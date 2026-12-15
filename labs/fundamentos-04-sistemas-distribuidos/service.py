import os,json
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path=="/health": data={"ok":True}
        elif self.path=="/catalog/book": data={"sku":"book","price_cents":1200,"node":os.environ["NODE"]}
        else:
            self.send_error(404)
            return
        body=json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(body)))
        self.end_headers()
        self.wfile.write(body)
ThreadingHTTPServer(("0.0.0.0",8000),Handler).serve_forever()
