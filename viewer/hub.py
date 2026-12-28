"""Private Townhaus ride archive behind Caddy. Only completed files are visible."""

import hashlib
import hmac
import json
import os
import re
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

from serve import Viewer

ROOT = Path("/data")
HOST = "motor.home.arpa"
CHUNK = 256 * 1024
MAX_RIDE = 128 * 1024 * 1024
LOCK = threading.Lock()
TRASH = ROOT / ".trash"


def summary(path):
    start = None
    duration = distance = fixes = obd = 0
    previous = None
    with path.open() as stream:
        for line in stream:
            try:
                row = json.loads(line)
                elapsed = float(row["elapsed_s"])
                start = start or row.get("received_at")
                duration = elapsed
                if row["type"] == "obd":
                    obd += 1
                if not row.get("fix_valid") or row.get("sentence_type") != "RMC":
                    continue
                fields = row["nmea"].split(",")
                if not fields[3] or not fields[5]:
                    continue
                speed = float(fields[7]) * 1.15078
                if previous:
                    dt = elapsed - previous[0]
                    if 0 < dt <= 4:
                        distance += dt * (speed + previous[1]) / 7200
                previous = elapsed, speed
                fixes += 1
            except (ValueError, TypeError, KeyError, IndexError, AttributeError):
                continue
    return dict(name=path.name, start=start, duration=duration, miles=distance,
                fixes=fixes, obd=obd, deleted=path.parent == TRASH)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


class Hub(Viewer):
    def authorized(self, role):
        if self.headers.get("Host") != HOST:
            self.send_error(403)
            return False
        value = self.headers.get("Authorization", "").encode()
        if hmac.compare_digest(hashlib.sha256(value).hexdigest(), self.server.auth[role]):
            return True
        self.send_response(401)
        if role == "viewer":
            self.send_header("WWW-Authenticate", 'Basic realm="Townhaus Motor"')
        self.send_header("Content-Length", "0")
        self.end_headers()
        return False

    def do_GET(self):
        if not self.authorized("viewer"):
            return
        if self.path == "/rides":
            self.result(200, rides=sorted(p.name for p in ROOT.glob("drive-*.jsonl")))
            return
        if self.path == "/library":
            with LOCK:
                paths = [*ROOT.glob("drive-*.jsonl"), *TRASH.glob("drive-*.jsonl")]
                rides = [summary(path) for path in sorted(paths, key=lambda p: p.name, reverse=True)]
            self.result(200, rides=rides)
            return
        match = re.fullmatch(r"/rides/(drive-[0-9]{1,20}\.jsonl)", self.path)
        if match:
            self.serve_file(ROOT / match[1], "application/x-ndjson")
        else:
            self.serve_asset()

    def result(self, code, **data):
        body = json.dumps(data).encode()
        self.headers_for("application/json", len(body), code)
        self.wfile.write(body)

    def do_POST(self):
        if not self.authorized("viewer"):
            return
        if (self.headers.get("Origin") != "https://" + HOST
                or self.headers.get("X-Ride-Action") != "1"):
            self.send_error(403)
            return
        match = re.fullmatch(r"/(delete|restore)/(drive-[0-9]{1,20}\.jsonl)", self.path)
        if not match:
            self.send_error(404)
            return
        source, target = ROOT / match[2], TRASH / match[2]
        if match[1] == "restore":
            source, target = target, source
        with LOCK:
            if not source.is_file() or target.exists():
                self.send_error(409)
                return
            TRASH.mkdir(exist_ok=True)
            source.rename(target)
        self.result(200, success=True)

    def do_PUT(self):
        if not self.authorized("upload"):
            return
        match = re.fullmatch(r"/ingest/(drive-[0-9]{1,20}\.jsonl)", self.path)
        size = self.headers.get("Content-Length", "")
        offset = self.headers.get("Upload-Offset", "")
        if not match or not size.isdigit() or not offset.isdigit():
            self.send_error(400)
            return
        size, offset = int(size), int(offset)
        if size > CHUNK or offset + size > MAX_RIDE:
            self.send_error(413)
            return
        body = self.rfile.read(size)
        if len(body) != size or hashlib.sha256(body).hexdigest() != self.headers.get("Chunk-SHA256"):
            self.send_error(400)
            return
        final = ROOT / match[1]
        partial = final.with_suffix(".partial")
        checksum = self.headers.get("Ride-SHA256")
        with LOCK:
            archived = TRASH / final.name
            if archived.exists():
                final = archived
            if final.exists():
                if checksum and digest(final) == checksum:
                    self.result(200, offset=final.stat().st_size, sha256=checksum)
                else:
                    self.result(409, offset=final.stat().st_size, complete=True)
                return
            saved = partial.stat().st_size if partial.exists() else 0
            if saved != offset:
                self.result(409, offset=saved)
                return
            if body:
                with partial.open("ab") as stream:
                    stream.write(body)
                    stream.flush()
                    os.fsync(stream.fileno())
            if checksum:
                if not partial.exists() or digest(partial) != checksum:
                    self.send_error(422, "Ride checksum mismatch")
                    return
                partial.replace(final)
                directory = os.open(ROOT, os.O_RDONLY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
            self.result(200, offset=saved + size, sha256=checksum)


def main():
    with ThreadingHTTPServer(("0.0.0.0", 8765), Hub) as server:
        server.auth = json.loads(Path("/run/secrets/auth.json").read_text())
        server.serve_forever()


if __name__ == "__main__":
    main()
