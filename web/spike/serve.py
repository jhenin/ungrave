"""Serves the test pages, counts the bytes they download, and saves what they post back.
python serve.py PORT [OUTDIR [scores...]]: exits when a page posts /done (the interactive page,
app.html, never does unless opened as app.html?test=NAME).
Manual test: python serve.py 8000, then open http://127.0.0.1:8000/app.html"""
import http.server, json, os, pathlib, sys, threading, time, urllib.parse

HERE = pathlib.Path(__file__).resolve().parent
TESTS = HERE.parent.parent / 'tests'
port = int(sys.argv[1])
out = pathlib.Path(sys.argv[2] if len(sys.argv) > 2 else '/tmp/ungrave-web-out')
scores = sys.argv[3:]
out.mkdir(parents=True, exist_ok=True)
served = []          # (path, bytes, seconds since start)
t0 = time.time()

class H(http.server.SimpleHTTPRequestHandler):
    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map,
                      '.wasm': 'application/wasm', '.mjs': 'text/javascript', '.js': 'text/javascript',
                      '.whl': 'application/octet-stream', '.zip': 'application/zip'}

    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(HERE), **k)

    def log_message(self, *a):
        pass

    def end_headers(self):
        if self.path.startswith('/assets/'):
            self.send_header('Cache-Control', 'public, max-age=86400, immutable')
        super().end_headers()

    def do_GET(self):
        path = urllib.parse.unquote(self.path.split('?')[0])
        if path == '/scores.json':
            body = json.dumps(scores).encode()
            self.send_response(200); self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)
            return
        if path.startswith('/pdf/'):
            f = TESTS / path[5:]
            body = f.read_bytes()
            self.send_response(200); self.send_header('Content-Type', 'application/pdf')
            self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)
            served.append((path, len(body), time.time() - t0))
            return
        f = HERE / path.lstrip('/')
        if f.is_file():
            served.append((path, f.stat().st_size, time.time() - t0))
        super().do_GET()

    def do_POST(self):
        path = urllib.parse.unquote(self.path)
        body = self.rfile.read(int(self.headers['Content-Length']))
        if path.startswith('/out/'):
            (out / path[5:]).write_bytes(body)
        elif path == '/done':
            json.dump(served, open(out / 'served.json', 'w'), indent=0)
            threading.Thread(target=self.server.shutdown).start()
        self.send_response(204); self.end_headers()

http.server.ThreadingHTTPServer(('127.0.0.1', port), H).serve_forever()
