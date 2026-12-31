"""Optional local PAPER loop. Serve a fixed file allowlist only."""
import logging
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from zenalgo import run
import zenalgo_config as C


class Dashboard(BaseHTTPRequestHandler):
    def do_GET(self):
        resources = {"/":("index.html","text/html"),
                     "/index.html":("index.html","text/html"),
                     "/multi_scanner.js":("multi_scanner.js","text/javascript"),
                     "/live_terminal.css":("live_terminal.css","text/css"),
                     "/zenalgo_state.json":("runtime/zenalgo_state.json","application/json")}
        for name in ("multi_scanner_state.json","multi_scanner_events.json"):
            resources["/"+name]=("runtime/"+name,"application/json")
        try:
            path,mime = resources[urlsplit(self.path).path]
            body = Path(path).read_bytes()
        except (KeyError, FileNotFoundError):
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type",mime+"; charset=utf-8")
        self.send_header("Cache-Control","no-store")
        self.send_header("Content-Length",str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__=="__main__":
    server = ThreadingHTTPServer(("0.0.0.0",8080),Dashboard)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    while True:
        start=time.monotonic()
        delay=C.CYCLE_SECONDS
        try:
            run(Path("runtime"))
            delay=max(0,C.CYCLE_SECONDS-(time.monotonic()-start))
        except Exception:
            logging.exception("PAPER cycle failed, keeping previous snapshot")
        time.sleep(delay)
