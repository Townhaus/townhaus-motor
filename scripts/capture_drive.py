#!/usr/bin/env python3
"""Capture GPS and read-only OBD-II sessions on the Pi."""

import argparse
import json
import os
import re
import signal
import socket
import threading
import time
from datetime import datetime, timezone
from pathlib import Path


# Standard current-data PIDs. Each value is (metric, unit, bytes, interval in seconds, decoder).
PIDS = {
    0x0C: ("engine_rpm", "rpm", 2, 1, lambda data: int.from_bytes(data, "big") / 4),
    0x0D: ("vehicle_speed", "km/h", 1, 1, lambda data: data[0]),
    0x05: ("coolant_temperature", "C", 1, 1, lambda data: data[0] - 40),
    0x1F: ("engine_runtime", "s", 2, 5, lambda data: int.from_bytes(data, "big")),
    0x2F: ("fuel_level", "%", 1, 15, lambda data: data[0] * 100 / 255),
    0x42: ("control_module_voltage", "V", 2, 5, lambda data: int.from_bytes(data, "big") / 1000),
    0x46: ("ambient_temperature", "C", 1, 30, lambda data: data[0] - 40),
    0x5C: ("engine_oil_temperature", "C", 1, 5, lambda data: data[0] - 40),
    0x5E: ("engine_fuel_rate", "L/h", 2, 2, lambda data: int.from_bytes(data, "big") / 20),
    # 9D returns engine and vehicle rates in one reply. The first pair is the engine.
    0x9D: ("engine_fuel_rate_mass", "g/s", 4, 2, lambda data: int.from_bytes(data[:2], "big") / 50),
    0xA6: ("odometer", "km", 4, 60, lambda data: int.from_bytes(data, "big") / 10),
}


def parse_nmea(raw):
    """Return the route sentences and their fix status, including no-fix reports."""
    sentence = raw.strip().decode("ascii")
    match = re.fullmatch(r"\$([^*]+)\*([0-9a-fA-F]{2})", sentence)
    if not match:
        return None
    body, checksum = match.groups()
    actual_checksum = 0
    for character in body:
        actual_checksum ^= ord(character)
    if actual_checksum != int(checksum, 16):
        return None

    fields = body.split(",")
    kind = fields[0][2:]
    if kind == "RMC" and len(fields) >= 10:
        valid = fields[2] == "A"
    elif kind == "GGA" and len(fields) >= 10:
        valid = fields[6].isdigit() and int(fields[6]) > 0
    else:
        return None
    return {"sentence_type": kind, "fix_valid": valid, "nmea": sentence}


def collect_gps(args, stop, emit):
    import serial

    with serial.Serial(args.gps_device, args.baud, timeout=0.25, exclusive=True) as uart:
        partial = b""
        while not stop.is_set():
            raw = uart.read_until(size=256)
            partial += raw
            if raw.endswith(b"\n"):
                try:
                    fix = parse_nmea(partial)
                except UnicodeDecodeError:
                    fix = None
                if fix is not None:
                    emit("gps", **fix)
                partial = b""
            elif len(partial) >= 256:
                partial = b""


def elm_command(connection, command, timeout=2):
    """Read one complete adapter response up to its command prompt."""
    deadline = time.monotonic() + timeout
    connection.settimeout(timeout)
    connection.sendall(command.encode("ascii") + b"\r")
    response = bytearray()
    while time.monotonic() < deadline:
        connection.settimeout(max(0.001, deadline - time.monotonic()))
        chunk = connection.recv(512)
        if not chunk:
            raise ConnectionError("OBD adapter disconnected")
        response.extend(chunk)
        if b">" in response:
            return response.partition(b">")[0].decode("ascii", errors="replace")
        if len(response) >= 4096:
            raise ValueError("OBD response exceeded 4096 bytes")
    raise TimeoutError(f"No OBD prompt after {command}")


def pid_payloads(reply, pid, size):
    prefix = bytes((0x41, pid))
    for line in reply.splitlines():
        try:
            frame = bytes.fromhex("".join(line.split()))
        except ValueError:
            continue
        if frame.startswith(prefix) and len(frame) == len(prefix) + size:
            yield frame[len(prefix):]


def read_bmw_odometer(connection, direct=False):
    """Test the BMW-specific identifier without assuming this ECU supports it."""
    command = "221700" if direct else "223016"
    reply = elm_command(connection, command)
    result = {"reply": command + " · " + (reply.strip() or "Empty reply")}
    prefix = bytes.fromhex("621700" if direct else "623016")
    values = set()
    for line in reply.splitlines():
        try:
            frame = bytes.fromhex(line)
        except ValueError:
            continue
        if direct and frame.startswith(b"\xf1"):
            frame = frame[1:]
        if len(frame) == 6 and frame.startswith(prefix):
            values.add(int.from_bytes(frame[3:], "big"))
    if len(values) == 1:
        km = values.pop()
        if 0 < km < 2_000_000:
            return {**result, "km": km}
    if len(values) > 1:
        return {**result, "message": "Conflicting mileage readings."}
    return {**result, "message": "No usable mileage reading."}


def read_body_mileage(connection):
    """Use a separate parked session for the F-series FEM_BODY candidate."""
    try:
        for command in ("ATTP6", "ATSH6F1", "ATCEA40", "ATCRA640"):
            reply = elm_command(connection, command)
            if "OK" not in reply.split():
                return {"reply": command + " · " + reply.strip(), "message": "Adapter setup failed."}
        return read_bmw_odometer(connection, direct=True)
    finally:
        elm_command(connection, "ATD")


def check_odometer_request(connection, channel):
    if channel is None:
        return
    try:
        request = channel.recv(32)
    except BlockingIOError:
        return
    if not request:
        return
    result = read_bmw_odometer(connection)
    channel.send(json.dumps({"id": request.decode(), **result}).encode())


def discover_pids(connection, stop):
    supported = set()
    for base in range(0, max(PIDS), 0x20):
        if stop.is_set():
            break
        reply = elm_command(connection, f"01{base:02X}", timeout=8 if base == 0 else 2)
        bitmaps = list(pid_payloads(reply, base, 4))
        if base == 0 and not bitmaps:
            raise ValueError("No supported-PID response. Check that the ignition is on.")

        bitmap = 0
        for payload in bitmaps:
            bitmap |= int.from_bytes(payload, "big")
        for offset in range(1, 33):
            if bitmap & (1 << (32 - offset)):
                supported.add(base + offset)
        if not bitmap & 1:
            break
    return supported


def open_obd(address, channel, stop):
    """Open an RFCOMM socket and configure the adapter for standard PID reads."""
    connection = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
    try:
        connection.settimeout(6)
        connection.connect((address, channel))
        for command in ("ATE0", "ATL0", "ATS0", "ATH0", "ATSP0"):
            if stop.is_set():
                break
            if "OK" not in elm_command(connection, command).split():
                raise ValueError(f"OBD adapter rejected {command}")
        return connection
    except (OSError, ValueError):
        connection.close()
        raise


def poll_obd(args, stop, drive):
    """Release the adapter when the vehicle stops answering."""
    missing_rpm = 0
    with open_obd(args.obd_address, args.channel, stop) as connection:
        supported = discover_pids(connection, stop)
        selected = [pid for pid in PIDS if pid in supported]
        drive.emit("event", source="obd", event="supported_pids", pids=[f"{pid:02X}" for pid in selected])
        if not selected:
            return

        next_poll = dict.fromkeys(selected, time.monotonic())
        first_ambient = True
        while not stop.is_set():
            if drive.output is not None:
                check_odometer_request(connection, args.odometer_channel)
            for pid in selected:
                if stop.is_set() or drive.output is None:
                    return
                now = time.monotonic()
                if now < next_poll[pid]:
                    continue
                metric, unit, size, interval, decode = PIDS[pid]
                next_poll[pid] = now + interval
                reply = elm_command(connection, f"01{pid:02X}")
                data = next(pid_payloads(reply, pid, size), None)
                value = decode(data) if data is not None else None
                if pid == 0x46 and first_ambient and value is not None:
                    first_ambient = False
                    if value == -40:
                        # The BMW can report zero before its outside sensor is ready.
                        drive.emit("obd", metric=metric, unit=unit, value=None,
                                   raw_value=value, suspect="startup_temperature")
                        next_poll[pid] = time.monotonic() + 3
                        continue
                drive.emit("obd", metric=metric, unit=unit, value=value)
                if pid == 0x0C:
                    missing_rpm = missing_rpm + 1 if value is None else 0
                    if missing_rpm >= 3:
                        raise ConnectionError("No RPM replies")
            stop.wait(max(0, min(next_poll.values()) - time.monotonic()))


def moving(fix):
    if not fix["fix_valid"] or fix["sentence_type"] != "RMC":
        return False
    try:
        return float(fix["nmea"].split(",")[7]) >= 3  # knots
    except ValueError:
        return False


class Drive:
    """Keep the GPS receiver open between automatic trips, with one file per leg."""

    def __init__(self, args, output):
        self.args = args
        self.output = output
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.motion = 0
        self.parked_at = None
        self.detecting = args.mode_file is not None
        self.deadline = time.monotonic() + 30
        self.car = not self.detecting
        self.first_log = True
        if self.detecting:
            self.set_mode("checking")
        else:
            self.begin()

    def set_mode(self, mode):
        if self.args.mode_file:
            self.args.mode_file.write_text(mode)

    def open_trip(self):
        path = self.args.output if self.first_log else self.args.output.with_name(f"drive-{time.time_ns()}.jsonl")
        self.output = new_log(path)
        self.first_log = False
        self.begin()

    def begin(self):
        self.first_log = False
        self.parked_at = None
        self.started = self.last_activity = self.last_sync = time.monotonic()
        self.write("event", event="capture_started", schema_version=1)

    def write(self, kind, **data):
        now = time.monotonic()
        row = {
            "type": kind,
            "received_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "elapsed_s": round(now - self.started, 3),
            **data,
        }
        self.output.write(json.dumps(row) + "\n")
        self.output.flush()
        if now - self.last_sync >= 2:
            os.fsync(self.output.fileno())
            self.last_sync = now

    def emit(self, kind, **data):
        with self.lock:
            now = time.monotonic()
            if kind == "gps" and data["sentence_type"] == "RMC":
                self.motion = self.motion + 1 if moving(data) else 0
                if self.motion >= 2:
                    self.last_activity = now
                    if self.output is None:
                        self.open_trip()
                    self.wake.set()
            if kind == "event" and data.get("event") == "supported_pids" and not self.car:
                self.car = True
                self.detecting = False
                self.set_mode("car")
                if self.output is None:
                    self.open_trip()
            if self.output is None:
                return
            if (kind == "obd" and data["metric"] in ("vehicle_speed", "engine_rpm")
                    and (data["value"] or 0) > 0):
                self.last_activity = now
            self.write(kind, **data)

    def finish(self, reason):
        self.write("event", event="capture_stopped", reason=reason)
        os.fsync(self.output.fileno())
        self.output.close()
        self.output = None
        self.parked_at = time.monotonic()
        self.wake.clear()

    def check_idle(self):
        with self.lock:
            if self.detecting and time.monotonic() >= self.deadline:
                self.detecting = False
                self.set_mode("home")
            if (self.output and self.args.auto_idle
                    and time.monotonic() - self.last_activity >= self.args.auto_idle):
                self.finish("parked")
            if self.car and self.parked_at and self.args.poweroff_after:
                if time.monotonic() - self.parked_at >= self.args.poweroff_after:
                    Path("/run/townhaus-pairing/poweroff").touch(exist_ok=False)
                    return True
        return False


def collect_obd(args, stop, drive):
    """Try at startup, then wait for movement before reconnecting a sleeping adapter."""
    while not stop.is_set():
        drive.wake.clear()
        try:
            poll_obd(args, stop, drive)
            if stop.is_set() or drive.output is not None:
                return
        except (OSError, ValueError) as error:
            if stop.is_set():
                return
            drive.emit("event", source="obd", event="paused", detail=str(error))
        if drive.detecting and time.monotonic() < drive.deadline:
            if stop.wait(5):
                return
            if drive.detecting and time.monotonic() < drive.deadline:
                continue
        # Discard movement from before the disconnect. Require two new moving fixes.
        with drive.lock:
            drive.wake.clear()
            drive.motion = 0
        while not stop.is_set():
            if not drive.wake.wait(0.25):
                continue
            if stop.wait(2):
                return
            with drive.lock:
                if drive.output is None or drive.motion < 2:
                    drive.wake.clear()
                    continue
                drive.write("event", source="obd", event="reconnecting")
                break


def capture(args, output, stop):
    drive = Drive(args, output)

    def run_sensor(name, collect, target):
        try:
            collect(args, stop, target)
        except (OSError, ValueError, ImportError, AttributeError) as error:
            if not stop.is_set():
                print(f"{name}: {error}", flush=True)
                drive.emit("event", source=name, event="error", detail=str(error))

    workers = [threading.Thread(target=run_sensor, args=("gps", collect_gps, drive.emit))]
    if args.obd_address:
        workers.append(threading.Thread(target=run_sensor, args=("obd", collect_obd, drive)))
    for worker in workers:
        worker.start()
    while any(worker.is_alive() for worker in workers):
        for worker in workers:
            worker.join(timeout=0.25)
        if not stop.is_set() and drive.check_idle():
            stop.set()
    with drive.lock:
        if drive.output:
            drive.finish("requested" if stop.is_set() else "sources_ended")
    return 0 if stop.is_set() else 1


def new_log(path):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    # An uploader can read the growing file, but must wait for close before publishing it.
    import fcntl
    fcntl.flock(descriptor, fcntl.LOCK_EX)
    return os.fdopen(descriptor, "w", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new JSON Lines file")
    parser.add_argument("--auto-idle", type=int, default=0, help="Save after this many stationary seconds and resume on motion")
    parser.add_argument("--poweroff-after", type=int, default=0, help="Request shutdown this many seconds after parking")
    parser.add_argument("--mode-file", type=Path, help="Detect the car before starting and report the current mode")
    parser.add_argument("--gps-device", default="/dev/serial0")
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--obd-address", help="paired Bluetooth Classic device MAC address")
    parser.add_argument("--channel", type=int, help="RFCOMM Serial Port channel reported by sdptool")
    parser.add_argument("--odometer-fd", type=int, help=argparse.SUPPRESS)
    args = parser.parse_args()
    args.odometer_channel = None
    if args.odometer_fd is not None:
        args.odometer_channel = socket.socket(fileno=args.odometer_fd)
        args.odometer_channel.setblocking(False)
    if args.mode_file and not args.obd_address:
        parser.error("Automatic mode detection requires a paired adapter")
    if args.auto_idle < 0 or args.poweroff_after < 0 or (args.poweroff_after and not args.auto_idle):
        parser.error("Use nonnegative timers and enable --auto-idle before --poweroff-after")
    if args.obd_address and not re.fullmatch(r"(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}", args.obd_address):
        parser.error("--obd-address must be a Bluetooth MAC address")
    if bool(args.obd_address) != (args.channel is not None) or (
        args.channel is not None and not 1 <= args.channel <= 30
    ):
        parser.error("provide --obd-address and --channel (1–30) together")

    stop = threading.Event()
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, lambda *_: stop.set())
    try:
        if args.mode_file:
            return capture(args, None, stop)
        with new_log(args.output) as output:
            print(f"Recording to {args.output}", flush=True)
            return capture(args, output, stop)
    except OSError as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
