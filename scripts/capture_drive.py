#!/usr/bin/env python3
"""Capture a manually started GPS and read-only OBD-II session on the Pi."""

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
    0x2F: ("fuel_level", "%", 1, 15, lambda data: data[0] * 100 / 255),
    0x42: ("control_module_voltage", "V", 2, 5, lambda data: int.from_bytes(data, "big") / 1000),
    0x5C: ("engine_oil_temperature", "C", 1, 5, lambda data: data[0] - 40),
    0x5E: ("engine_fuel_rate", "L/h", 2, 2, lambda data: int.from_bytes(data, "big") / 20),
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


def collect_obd(args, stop, emit):
    with open_obd(args.obd_address, args.channel, stop) as connection:
        supported = discover_pids(connection, stop)
        selected = [pid for pid in PIDS if pid in supported]
        emit("event", source="obd", event="supported_pids", pids=[f"{pid:02X}" for pid in selected])
        if not selected:
            return

        next_poll = dict.fromkeys(selected, time.monotonic())
        while not stop.is_set():
            for pid in selected:
                if stop.is_set():
                    return
                now = time.monotonic()
                if now < next_poll[pid]:
                    continue
                metric, unit, size, interval, decode = PIDS[pid]
                next_poll[pid] = now + interval
                reply = elm_command(connection, f"01{pid:02X}")
                data = next(pid_payloads(reply, pid, size), None)
                emit("obd", metric=metric, unit=unit, value=decode(data) if data is not None else None)
            stop.wait(max(0, min(next_poll.values()) - time.monotonic()))


def capture(args, output, stop):
    started = time.monotonic()
    lock = threading.Lock()
    last_sync = started

    def emit(kind, **data):
        nonlocal last_sync
        with lock:
            now = time.monotonic()
            row = {
                "type": kind,
                "received_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                "elapsed_s": round(now - started, 3),
                **data,
            }
            output.write(json.dumps(row) + "\n")
            output.flush()
            if now - last_sync >= 2:
                os.fsync(output.fileno())
                last_sync = now

    def run_sensor(name, collect):
        try:
            collect(args, stop, emit)
        except (OSError, ValueError, ImportError, AttributeError) as error:
            if not stop.is_set():
                print(f"{name}: {error}", flush=True)
                emit("event", source=name, event="error", detail=str(error))

    workers = [threading.Thread(target=run_sensor, args=("gps", collect_gps))]
    if args.obd_address:
        workers.append(threading.Thread(target=run_sensor, args=("obd", collect_obd)))
    emit("event", event="capture_started", schema_version=1)
    for worker in workers:
        worker.start()
    while any(worker.is_alive() for worker in workers):
        for worker in workers:
            worker.join(timeout=0.25)
    emit("event", event="capture_stopped", reason="requested" if stop.is_set() else "sources_ended")
    os.fsync(output.fileno())
    return 0 if stop.is_set() else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new JSON Lines file")
    parser.add_argument("--gps-device", default="/dev/serial0")
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--obd-address", help="paired Bluetooth Classic device MAC address")
    parser.add_argument("--channel", type=int, help="RFCOMM Serial Port channel reported by sdptool")
    args = parser.parse_args()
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
        descriptor = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            print(f"Recording to {args.output}", flush=True)
            return capture(args, output, stop)
    except OSError as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
