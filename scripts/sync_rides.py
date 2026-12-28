"""Resume JSONL uploads over authenticated HTTPS without blocking the recorder."""

import argparse
import fcntl
import hashlib
import http.client
import json
import ssl
import time
from pathlib import Path

CHUNK = 256 * 1024
CONFIG = Path("/etc/townhaus-motor")


class Client:
    def __init__(self, host, config):
        self.host = host
        self.context = ssl.create_default_context(cafile=str(config / "ca.crt"))
        self.token = (config / "upload.key").read_text().strip()

    def send(self, name, offset, body, checksum=None):
        headers = {
            "Authorization": "Bearer " + self.token,
            "Upload-Offset": str(offset),
            "Chunk-SHA256": hashlib.sha256(body).hexdigest(),
        }
        if checksum:
            headers["Ride-SHA256"] = checksum
        connection = http.client.HTTPSConnection(self.host, context=self.context, timeout=8)
        try:
            connection.request("PUT", "/ingest/" + name, body, headers)
            response = connection.getresponse()
            if response.status not in (200, 409):
                raise OSError(f"Upload returned HTTP {response.status}")
            return json.loads(response.read(4096))
        finally:
            connection.close()

    def upload(self, path, finished=True):
        size = path.stat().st_size
        if not size:
            return
        reply = self.send(path.name, 0, b"")
        offset = reply["offset"]
        if not 0 <= offset <= size:
            raise ValueError("Remote size exceeds local ride")
        with path.open("rb") as stream:
            stream.seek(offset)
            while offset < size:
                chunk = stream.read(min(CHUNK, size - offset))
                if not chunk:
                    raise OSError("Ride changed during upload")
                reply = self.send(path.name, offset, chunk)
                if reply["offset"] != offset + len(chunk):
                    raise OSError("Unexpected upload offset")
                offset = reply["offset"]
            if not finished:
                return
            stream.seek(0)
            checksum = hashlib.file_digest(stream, "sha256").hexdigest()
        reply = self.send(path.name, size, b"", checksum)
        if reply.get("sha256") != checksum or reply["offset"] != size:
            raise ValueError("Server did not confirm the ride checksum")
        return checksum


def sync_loop(directory):
    client = Client("motor.home.arpa", CONFIG)
    while True:
        try:
            for path in sorted(directory.glob("drive-*.jsonl")):
                receipt = path.with_suffix(".synced")
                if receipt.exists():
                    continue
                with path.open("rb") as stream:
                    try:
                        fcntl.flock(stream, fcntl.LOCK_SH | fcntl.LOCK_NB)
                        finished = True
                    except BlockingIOError:
                        finished = False
                    checksum = client.upload(path, finished=finished)
                if checksum:
                    receipt.write_text(checksum)
                    print(f"Uploaded {path.name}", flush=True)
            time.sleep(5)
        except (OSError, ValueError, http.client.HTTPException) as error:
            print(f"Upload pending: {error}", flush=True)
            time.sleep(15)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logs", nargs="+", type=Path)
    parser.add_argument("--config", type=Path, default=CONFIG)
    parser.add_argument("--host", default="motor.home.arpa")
    args = parser.parse_args()
    client = Client(args.host, args.config)
    for path in args.logs:
        print(path.name, client.upload(path))


if __name__ == "__main__":
    main()
