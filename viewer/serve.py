"""Serve only the selected drive logs and the viewer assets on loopback."""

import argparse
import json
import shutil
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ASSETS = {
    "/list": ("list.html", "text/html"),
    "/list.js": ("list.js", "text/javascript"),
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
    "/leaflet.js": ("node_modules/leaflet/dist/leaflet.js", "text/javascript"),
    "/leaflet.css": ("node_modules/leaflet/dist/leaflet.css", "text/css"),
}


class Viewer(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
            self.send_error(403)
            return
        if self.path == "/rides":
            data = json.dumps([path.name for path in self.server.rides]).encode()
            self.headers_for("application/json", len(data))
            self.wfile.write(data)
            return
        if self.path in self.server.logs:
            self.serve_file(self.server.logs[self.path], "application/x-ndjson")
        else:
            self.serve_asset()

    def serve_asset(self):
        path = self.path.partition("?")[0]
        if path not in ASSETS:
            self.send_error(404)
            return
        name, content_type = ASSETS[path]
        self.serve_file(ROOT / name, content_type)

    def serve_file(self, path, content_type):
        try:
            stream = path.open("rb")
        except OSError:
            self.send_error(404)
            return
        with stream:
            self.headers_for(content_type, path.stat().st_size)
            shutil.copyfileobj(stream, self.wfile)

    def headers_for(self, content_type, length, status=200):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.end_headers()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logs", nargs="+", type=Path)
    parser.add_argument("--port", default=8765, type=int)
    args = parser.parse_args()
    if not (ROOT / ASSETS["/leaflet.js"][0]).is_file():
        parser.error("Run npm ci --prefix viewer first.")
    for path in args.logs:
        if path.suffix != ".jsonl" or not path.is_file():
            parser.error(f"Expected a JSONL drive file: {path}")
    with ThreadingHTTPServer(("127.0.0.1", args.port), Viewer) as server:
        server.rides = args.logs
        server.logs = {f"/rides/{i}": path for i, path in enumerate(args.logs)}
        print(f"http://127.0.0.1:{server.server_port}/", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
