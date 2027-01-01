"""Local phone controls for the Townhaus Motor recorder."""

import hmac
import ipaddress
import json
import os
import pty
import re
import secrets
import select
import shutil
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from capture_drive import elm_command, open_obd, pid_payloads, read_bmw_odometer, read_body_mileage
from sync_rides import CONFIG, sync_loop

STATE = Path("/var/lib/townhaus-pairing")
DEVICE = STATE / "adapter.json"
DRIVES = STATE / "drives"
POWEROFF = Path("/run/townhaus-pairing/poweroff")
MODE = POWEROFF.with_name("mode")
PAGE = Path(__file__).with_name("index.html").read_bytes()
ADDRESS = r"(?:[0-9A-F]{2}:){5}[0-9A-F]{2}"
NAME = re.compile(r"vLinker BM(?:-Android|\+)?", re.I)
LOCK = threading.Lock()
process = None
current_log = None
odometer_channel = None


def run(*args, timeout=10):
    result = subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=timeout)
    if result.returncode:
        raise ValueError(f"{args[0]} failed. Check that the BMW is awake and BimmerLink is disconnected.")
    return result.stdout


def adapters():
    devices = {}
    for line in run("bluetoothctl", "devices").splitlines():
        match = re.fullmatch(rf"Device ({ADDRESS}) (.+)", line.strip(), re.I)
        if match and NAME.fullmatch(match[2]):
            devices[match[1].upper()] = match[2]
    return devices


def paired(address):
    info = run("bluetoothctl", "info", address)
    return bool(re.search(r"^\s*Paired: yes$", info, re.M))


def pair(address):
    # Keep the agent in the same interactive session as the pairing request.
    master, slave = pty.openpty()
    try:
        with subprocess.Popen(
            ["bluetoothctl", "--agent", "KeyboardDisplay"], stdin=slave, stdout=slave, stderr=slave
        ) as agent:
            try:
                deadline = time.monotonic() + 30
                buffer = b""
                requested = False
                while time.monotonic() < deadline and agent.poll() is None:
                    if not select.select([master], [], [], 0.5)[0]:
                        continue
                    buffer = (buffer + os.read(master, 4096))[-8192:]
                    if not requested and b"Agent registered" in buffer:
                        os.write(master, f"pair {address}\n".encode())
                        requested = True
                        buffer = b""
                    elif b"Enter PIN code:" in buffer:
                        os.write(master, b"1234\n")
                        buffer = b""
                    elif b"Pairing successful" in buffer:
                        return
                    elif b"Failed to pair" in buffer or b"Confirm passkey" in buffer:
                        break
                raise ValueError("Pairing failed. Disconnect BimmerLink, wake the car and scan again.")
            finally:
                agent.kill()
    finally:
        os.close(slave)
        os.close(master)


def serial_channel(output):
    for record in output.split("Service Name:"):
        if "0x1101" in record and "RFCOMM" in record:
            match = re.search(r"Channel:\s*(\d+)", record)
            if match and 1 <= int(match[1]) <= 30:
                return int(match[1])
    raise ValueError("No Bluetooth Classic serial channel found. Wake the adapter and retry.")


def configure(address):
    if address not in adapters():
        raise ValueError("Select a vLinker BM+ from the scan results.")
    if not paired(address):
        pair(address)
    if not paired(address):
        raise ValueError("BlueZ did not confirm pairing. Scan again.")
    # The BM+ can omit its serial service from the public browse group.
    channel = serial_channel(run("sdptool", "search", "--bdaddr", address, "SP", timeout=15))
    adapter = {"address": address, "channel": channel}
    temporary = DEVICE.with_suffix(".tmp")
    temporary.write_text(json.dumps(adapter))
    temporary.replace(DEVICE)
    return adapter


def read_rpm(adapter):
    with open_obd(adapter["address"], adapter["channel"], threading.Event()) as connection:
        reply = elm_command(connection, "010C", timeout=8)
        data = next(pid_payloads(reply, 0x0C, 2), None)
    if data is None:
        raise ValueError("No RPM reply. Start the engine while parked and try again.")
    return int.from_bytes(data, "big") / 4


def test_odometer(adapter):
    if not recording():
        with open_obd(adapter["address"], adapter["channel"], threading.Event()) as connection:
            results = [read_bmw_odometer(connection)]
            try:
                results.append(read_body_mileage(connection))
            except (OSError, ValueError):
                results.append({"reply": "FEM_BODY", "message": "Adapter connection lost."})
            return {"results": results}
    if odometer_channel is None or not drive_status()["active"]:
        raise ValueError("Wait for a live OBD connection or stop recording before testing.")
    request = secrets.token_hex(8)
    odometer_channel.send(request.encode())
    deadline = time.monotonic() + 5
    while True:
        ready, _, _ = select.select([odometer_channel], [], [], max(0, deadline - time.monotonic()))
        if not ready:
            break
        result = json.loads(odometer_channel.recv(512))
        if result.pop("id") == request:
            return {"results": [result]}
    raise ValueError("No live OBD reply. Check the ignition and wait for RPM before retrying.")


def recording():
    return process is not None and process.poll() is None


def start_drive(adapter, automatic=False, detect=False):
    global process, current_log, odometer_channel
    if recording():
        raise ValueError("A drive is already recording.")
    DRIVES.mkdir(exist_ok=True)
    current_log = DRIVES / f"drive-{time.time_ns()}.jsonl"
    command = [sys.executable, "-B", str(Path(__file__).with_name("capture_drive.py")), str(current_log)]
    if adapter:
        command.extend(["--obd-address", adapter["address"], "--channel", str(adapter["channel"])])
    if automatic:
        command.extend(["--auto-idle", "90", "--poweroff-after", os.getenv("PARKED_POWEROFF_SECONDS", "0")])
    MODE.unlink(missing_ok=True)
    if detect:
        command.extend(["--mode-file", str(MODE)])
    if odometer_channel:
        odometer_channel.close()
        odometer_channel = None
    if adapter:
        odometer_channel, child = socket.socketpair(type=socket.SOCK_DGRAM)
        odometer_channel.setblocking(False)
        with child:
            command.extend(["--odometer-fd", str(child.fileno())])
            process = subprocess.Popen(command, pass_fds=(child.fileno(),))
    else:
        process = subprocess.Popen(command)
    # Wait until the recorder has installed its signal handlers and opened its log.
    deadline = time.monotonic() + 5
    while recording() and time.monotonic() < deadline:
        ready = MODE if detect else current_log
        if ready.exists() and ready.stat().st_size:
            return
        time.sleep(0.05)
    if recording():
        process.terminate()
    raise ValueError("The recorder did not start. Check the Pi and try again.")


def stop_drive():
    if recording():
        process.terminate()
        if process.wait(timeout=25) != 0:
            raise ValueError("The recorder stopped unexpectedly. Check the log before powering off.")


def drive_status():
    running = recording()
    mode = MODE.read_text() if running and MODE.exists() else None
    path = max(DRIVES.glob("drive-*.jsonl"), key=lambda file: file.stat().st_mtime_ns, default=None)
    if not path or not path.exists():
        return {"active": running and mode not in ("checking", "home"), "mode": mode}
    # Only read the last few seconds of the file, even on long drives.
    with path.open("rb") as log:
        log.seek(max(0, path.stat().st_size - 16384))
        rows = log.read().splitlines()
    status = {"active": running, "file": path.name, "complete": False, "mode": mode}
    for raw in rows:
        try:
            row = json.loads(raw)
        except ValueError:
            continue
        status["seconds"] = round(row["elapsed_s"])
        if row["type"] == "gps":
            status["gps"] = "Fix" if row["fix_valid"] else "Searching"
        elif row["type"] == "obd" and row["metric"] == "engine_rpm":
            status["rpm"] = row["value"]
        elif row.get("event") == "error":
            status[row["source"] + "_error"] = row["detail"]
        elif row.get("event") == "paused":
            status["obd_error"] = "Paused until movement"
            status.pop("rpm", None)
        elif row.get("event") == "reconnecting":
            status.pop("obd_error", None)
        elif row.get("event") == "capture_stopped":
            status["complete"] = row["reason"] in ("requested", "parked")
            status["active"] = False
            status["armed"] = running and row["reason"] == "parked"
    if mode in ("checking", "home") and not current_log.exists():
        status["active"] = False
        status["armed"] = False
    return status


def action(path, data):
    if POWEROFF.exists():
        raise ValueError("Shutdown is in progress.")
    if path in ("/scan", "/pair", "/rpm", "/start") and recording():
        if not MODE.exists() or MODE.read_text() != "home" or drive_status()["active"]:
            raise ValueError("Stop the drive before using Bluetooth setup or starting another drive.")
        if path in ("/start", "/pair"):
            stop_drive()
    if path == "/scan":
        run("bluetoothctl", "--timeout", "10", "scan", "bredr", timeout=15)
        return {"devices": adapters()}
    if path == "/pair":
        adapter = configure(data.get("address"))
        start_drive(adapter, automatic=True, detect=True)
        return {"adapter": adapter, "drive": drive_status()}
    adapter = json.loads(DEVICE.read_text()) if DEVICE.exists() else None
    if path == "/start":
        if not adapter and data.get("gpsOnly") is not True:
            raise ValueError("Pair the vLinker first or choose GPS only.")
        start_drive(None if data.get("gpsOnly") is True else adapter, automatic=True)
    if path == "/stop":
        stop_drive()
    if path == "/shutdown":
        if data.get("confirm") is not True:
            raise ValueError("Confirm shutdown first.")
        stop_drive()
        POWEROFF.touch(exist_ok=False)
        return {"shutdown": True}
    if path in ("/status", "/start", "/stop"):
        return {"adapter": adapter, "drive": drive_status()}
    if path == "/rpm" and adapter:
        return {"rpm": read_rpm(adapter)}
    if path == "/odometer" and adapter:
        return test_odometer(adapter)
    raise ValueError("Pair the adapter first.")


class Handler(BaseHTTPRequestHandler):
    def respond(self, status, body, content_type="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(body)

    def allowed(self):
        client = ipaddress.ip_address(self.client_address[0])
        return client.is_private and not client.is_link_local

    def do_GET(self):
        if self.path == "/" and self.allowed():
            self.respond(200, PAGE, "text/html; charset=utf-8")
        else:
            self.send_error(404)

    def do_POST(self):
        if not self.allowed() or not hmac.compare_digest(
            self.headers.get("Authorization", "").encode(), self.server.token
        ):
            self.send_error(403)
            return
        length = self.headers.get("Content-Length", "")
        if not length.isdigit() or not 0 < int(length) <= 256:
            self.send_error(400)
            return
        try:
            data = json.loads(self.rfile.read(int(length)))
            if not isinstance(data, dict) or not isinstance(data.get("address", ""), str):
                raise ValueError("Invalid request.")
            with LOCK:
                if self.path == "/download":
                    status = drive_status()
                    if status["active"] or not status.get("file"):
                        raise ValueError("Stop recording before downloading a drive.")
                    log = (DRIVES / status["file"]).open("rb")
                else:
                    log = None
                    result = action(self.path, data)
        except (OSError, subprocess.TimeoutExpired):
            result = {"error": "The operation could not finish. Check the recorder status before retrying."}
        except ValueError as error:
            result = {"error": str(error)}
        else:
            if log:
                with log:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/x-ndjson")
                    self.send_header("Content-Disposition", f'attachment; filename="{status["file"]}"')
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Length", str(os.fstat(log.fileno()).st_size))
                    self.end_headers()
                    shutil.copyfileobj(log, self.wfile)
                return
        self.respond(200, json.dumps(result).encode())


def main():
    token = STATE / "token"
    if not token.exists():
        token.write_text(secrets.token_urlsafe(24))
    with ThreadingHTTPServer(("0.0.0.0", 8080), Handler) as server:
        server.token = token.read_bytes()
        if DEVICE.exists():
            try:
                start_drive(json.loads(DEVICE.read_text()), automatic=True, detect=True)
            except (OSError, ValueError, KeyError) as error:
                print(f"Automatic recording failed: {error}", flush=True)
        if (CONFIG / "upload.key").exists():
            threading.Thread(target=sync_loop, args=(DRIVES,), daemon=True).start()
        server.serve_forever()


if __name__ == "__main__":
    main()
