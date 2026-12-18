#!/usr/bin/env python3
"""Loopback-only API recorder and local save store for offline-client experiments.

The original client response schema is not available in the supplied files. Requests
are recorded and answered with a small JSON success envelope for protocol discovery.
"""
from __future__ import annotations

import json
import hashlib
import os
import urllib.request
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

HERE = Path(__file__).resolve().parent
HOST = "127.0.0.1"
PORT = 8080
MODE = os.environ.get("OFFLINE_MODE", "md5reg").strip().lower()
LOG = HERE / "requests.jsonl"
SAVE = HERE / "save.json"
LOCK = threading.Lock()


def read_save() -> dict:
    try:
        data = json.loads(SAVE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {"version": 1, "account": {}, "character": {}, "last_seen_utc": None}


def write_save(data: dict) -> None:
    temp = SAVE.with_suffix(".json.tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(SAVE)


class Handler(BaseHTTPRequestHandler):
    server_version = "OfflineClientProbe/0.1"

    def log_message(self, fmt: str, *args: object) -> None:
        return

    def _handle(self) -> None:
        parts = urlsplit(self.path)
        length = min(int(self.headers.get("Content-Length", "0") or 0), 2_000_000)
        body = self.rfile.read(length) if length else b""
        record = {
            "time_utc": datetime.now(timezone.utc).isoformat(),
            "method": self.command,
            "path": parts.path,
            "query": parse_qs(parts.query, keep_blank_values=True),
            "headers": {k: v for k, v in self.headers.items()},
            "body_utf8": body.decode("utf-8", errors="replace"),
            "body_hex": body.hex(),
        }
        with LOCK:
            with LOG.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")

        # Response mode is selected through OFFLINE_MODE so protocol probes can
        # compare the client's behavior without editing this file each time.
        form = parse_qs(body.decode("utf-8", errors="replace"), keep_blank_values=True)
        action = (form.get("a") or [""])[0]
        username = (form.get("username") or ["jinggai"])[0]
        if MODE == "proxy":
            # Forward one probe to the historical endpoint so the exact
            # response schema can be captured without modifying the client.
            try:
                upstream = urllib.request.Request(
                    "http://mir.uuuyx.com/mir/game/do.php", data=body,
                    headers={"User-Agent": self.headers.get("User-Agent", "Mozilla/4.0"),
                             "Content-Type": self.headers.get("Content-Type", "application/x-www-form-urlencoded"),
                             "Referer": "http://mir.uuuyx.com/mir/"})
                with urllib.request.urlopen(upstream, timeout=20) as ur:
                    payload = ur.read(2_000_000)
                response = None
            except Exception as exc:
                payload = json.dumps({"b": -1, "t": str(exc)}, ensure_ascii=False).encode("utf-8")
                response = None
        elif action == "reg":
            # Character creation follows the accepted login envelope.  Keep
            # the response small for protocol probing, with a richer variant
            # available when the client expects account/character metadata.
            name = (form.get("name") or ["offlinehero"])[0]
            job = int((form.get("job") or ["0"])[0] or 0)
            sex = int((form.get("sex") or ["0"])[0] or 0)
            if MODE == "regb0":
                response = {"b": 0, "t": "ok"}
            elif MODE == "regbm1":
                response = {"b": -1, "t": "ok"}
            elif MODE in ("regb1", "full", "md5reg"):
                response = {"b": 1}
            elif MODE == "regfull":
                response = {"b": 1, "t": "ok", "u": "jinggai", "s": 5,
                            "v": 1, "d": {"name": name, "job": job, "sex": sex},
                            "gameurl": "http://127.0.0.1:8080/",
                            "character": {"name": name, "job": job, "sex": sex}}
            else:
                response = {"code": 0, "success": True, "msg": "local probe", "data": {}}
            if response.get("b") == 1:
                saved = read_save()
                saved["character"] = {"name": name, "job": job, "sex": sex, "created_utc": datetime.now(timezone.utc).isoformat()}
                saved["last_seen_utc"] = datetime.now(timezone.utc).isoformat()
                write_save(saved)
        elif action in ("login", "goarea"):
            if MODE.startswith("b") and MODE[1:].lstrip("-").isdigit():
                response = {"b": int(MODE[1:])}
            elif MODE == "success":
                response = {"b": 1, "account": {"username": (form.get("username") or [""])[0]}, "server": 5}
            elif MODE in ("md5", "md5reg"):
                seed = "|".join((form.get(k) or [""])[0] for k in ("username", "password", "val", "var", "t", "server"))
                response = {"b": 1, "t": "ok", "md5": hashlib.md5(seed.encode()).hexdigest()}
            elif MODE in ("full", "regfull"):
                # Candidate success envelope inferred from the web client and
                # native client's short response keys.
                response = {"b": 1, "t": "ok", "u": (form.get("username") or ["jinggai"])[0],
                            "s": 5, "v": 1, "d": {},
                            "account": {"username": (form.get("username") or ["jinggai"])[0]},
                            "server": 5}
            elif MODE == "area":
                response = {"b": 1, "area": [{"id": 5, "name": "单机一区", "state": 1}], "server": 5}
            elif MODE == "null":
                response = None
            else:
                response = {"b": 0}
            if isinstance(response, dict) and response.get("b") == 1:
                saved = read_save()
                saved["account"] = {"username": username, "server": int((form.get("server") or ["5"])[0] or 5)}
                saved["last_seen_utc"] = datetime.now(timezone.utc).isoformat()
                write_save(saved)
        else:
            saved = read_save()
            response = ({"b": 1, "t": "ok", "d": saved}
                        if MODE in ("full", "regfull", "md5reg")
                        else {"code": 0, "success": True, "msg": "local probe", "data": {}})
        if response is not None:
            payload = json.dumps(response, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(payload)
        print(f"MODE={MODE} {record['method']} {self.path} action={action!r} ({len(body)} body bytes) -> {response!r}", flush=True)

    do_GET = _handle
    do_POST = _handle
    do_PUT = _handle


def main() -> None:
    if SAVE.exists():
        try:
            json.loads(SAVE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            SAVE.rename(SAVE.with_name(f"save.corrupt-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"))
    else:
        write_save({"version": 1, "account": {}, "character": {}, "last_seen_utc": None})
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"Listening on http://{HOST}:{PORT}/ (loopback only)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
