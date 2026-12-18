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
import random
import time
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
DATA_FILE = HERE / "data" / "data.dll"
try:
    GAME_DATA = json.loads(DATA_FILE.read_text(encoding="utf-8"))
except (OSError, json.JSONDecodeError):
    GAME_DATA = {"map": [], "monster": [], "boss": [], "item": []}
DATA_FILE = HERE / "data" / "data - 副本.dll"
_DATA = None


def _new_state() -> dict:
    """Return the smallest useful local character state.

    The native client asks for several independent resources immediately after
    character creation.  Keeping those resources in one save file lets the
    loopback service answer every request consistently, even when the client is
    restarted.
    """
    now = datetime.now(timezone.utc).isoformat()
    return {
        "version": 2,
        "account": {"username": "", "server": 5, "userid": 1},
        "character": {
            "name": "offlinehero", "job": 0, "sex": 0,
            "userid": 1, "area": 5, "areaname": "单机一区",
            "level": 1, "gamelvl": 1, "exp": 0, "next_exp": 100,
            "gold": 1000, "yuanbao": 100, "hp": 100, "maxhp": 100,
            "mp": 50, "maxmp": 50, "map": 1, "guajitime": 0,
            "za1": 10, "za2": 20, "zd1": 5, "zd2": 10, "speed": 10,
            "created_utc": now,
        },
        "skills": [],
        "items": {"bag": [], "warehouse": [], "equipment": []},
        "achievements": [],
        "hh": {"map": 1, "started": False, "guajitime": 0, "drops": []},
        "last_seen_utc": now,
    }


def normalize_save(data: dict) -> dict:
    """Upgrade older save files without discarding user-created values."""
    base = _new_state()
    if not isinstance(data, dict):
        return base
    for key, value in data.items():
        if key not in ("account", "character", "items", "hh"):
            base[key] = value
    for key in ("account", "character", "hh"):
        if isinstance(data.get(key), dict):
            base[key].update(data[key])
    if isinstance(data.get("items"), dict):
        base["items"].update(data["items"])
    for key in ("skills", "achievements"):
        if isinstance(data.get(key), list):
            base[key] = data[key]
    base["version"] = max(int(base.get("version", 1) or 1), 2)
    return base


def read_save() -> dict:
    try:
        data = json.loads(SAVE.read_text(encoding="utf-8"))
        return normalize_save(data)
    except (OSError, json.JSONDecodeError):
        return _new_state()


def write_save(data: dict) -> None:
    temp = SAVE.with_suffix(".json.tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(SAVE)


def game_data() -> dict:
    global _DATA
    if _DATA is None:
        try:
            _DATA = json.loads(DATA_FILE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            _DATA = {"map": [], "monster": [], "boss": [], "item": []}
    return _DATA


def _num(value, default=0):
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _find_row(kind: str, ident: int):
    return next((x for x in game_data().get(kind, []) if _num(x.get("id")) == ident), None)


def _drops(spec: str, limit: int = 3):
    out = []
    for entry in (spec or "").split("/"):
        bits = entry.split("|")
        if len(bits) < 4:
            continue
        if random.randint(1, 1000) > max(0, _num(bits[3])):
            continue
        qty = random.randint(_num(bits[1], 1), max(_num(bits[1], 1), _num(bits[2], 1)))
        out.append({"id": _num(bits[0]), "itemid": _num(bits[0]), "num": qty, "count": qty})
        if len(out) >= limit:
            break
    return out


def _apply_exp(saved: dict, amount: int):
    c = saved["character"]
    c["exp"] = _num(c.get("exp")) + max(0, amount)
    c["next_exp"] = max(100, _num(c.get("next_exp"), 100))
    while c["exp"] >= c["next_exp"]:
        c["exp"] -= c["next_exp"]
        c["level"] = _num(c.get("level"), 1) + 1
        c["gamelvl"] = c["level"]
        c["next_exp"] = int(c["next_exp"] * 1.25) + 25
        c["maxhp"] = _num(c.get("maxhp"), 100) + 20
        c["hp"] = c["maxhp"]
        c["maxmp"] = _num(c.get("maxmp"), 50) + 10
        c["mp"] = c["maxmp"]


def _grant(saved: dict, exp: int, money: int, drops=None):
    c = saved["character"]
    _apply_exp(saved, exp)
    c["gold"] = _num(c.get("gold"), 0) + max(0, money)
    c["qian"] = c["gold"]
    bag = saved.setdefault("items", {}).setdefault("bag", [])
    for drop in drops or []:
        existing = next((x for x in bag if _num(x.get("id", x.get("itemid"))) == drop["id"]), None)
        if existing:
            existing["num"] = _num(existing.get("num", existing.get("count")), 0) + drop["num"]
            existing["count"] = existing["num"]
        else:
            bag.append(drop)


def _battle_response(saved: dict, monster, ident: int):
    c = saved["character"]
    enemy_hp = _num(monster.get("zhp"), 100)
    player_atk = max(1, _num(c.get("za2"), 20) or 20)
    enemy_def = _num(monster.get("zd2"), 0)
    damage = max(1, player_atk - enemy_def)
    turns = max(1, (enemy_hp + damage - 1) // damage)
    exp = _num(monster.get("exp"), _num(_find_row("map", _num(c.get("map"), 1)).get("exp"), 20) if _find_row("map", _num(c.get("map"), 1)) else 20)
    money = _num(monster.get("money"), _num(_find_row("map", _num(c.get("map"), 1)).get("money"), 20) if _find_row("map", _num(c.get("map"), 1)) else 20)
    drops = _drops(monster.get("item", ""))
    _grant(saved, exp, money, drops)
    result = {"win": 1, "result": 1, "id": ident, "exp": exp, "money": money, "qian": money, "gold": money, "drop": drops, "drops": drops, "turns": turns}
    process = {"player": {"damage": damage}, "monster": {"hp": 0}, "turns": turns}
    return {"b": 1, "t": "ok", "d": result, "fight": result, "process": process, "result": result, **result}


def _advance_guaji(saved: dict):
    hh = saved.setdefault("hh", {})
    if not hh.get("started"):
        return {"count": 0, "exp": 0, "money": 0, "drop": []}
    now = datetime.now(timezone.utc)
    started = hh.get("started_utc")
    try:
        elapsed = max(0, int((now - datetime.fromisoformat(started)).total_seconds()))
    except (TypeError, ValueError):
        elapsed = 0
    elapsed = min(elapsed, 86400)
    count = min(1000, elapsed // 10)
    if count <= 0:
        return {"count": 0, "exp": 0, "money": 0, "drop": []}
    mp = _find_row("map", _num(hh.get("map"), 1)) or {}
    exp = _num(mp.get("exp"), 20) * count
    money = _num(mp.get("money"), 20) * count
    drops = []
    for _ in range(count):
        drops.extend(_drops(mp.get("item", ""), 1))
    _grant(saved, exp, money, drops)
    hh["started_utc"] = now.isoformat()
    hh["guajitime"] = _num(hh.get("guajitime")) + elapsed
    return {"count": count, "exp": exp, "money": money, "drop": drops}


def _state_view(saved: dict) -> dict:
    """Expose the aliases used by different client builds."""
    character = saved.get("character", {})
    account = saved.get("account", {})
    view = dict(character)
    view.update({
        "username": account.get("username", ""),
        "userid": character.get("userid", account.get("userid", 1)),
        "area": character.get("area", account.get("server", 5)),
        "areaname": character.get("areaname", "单机一区"),
        "ver": 1,
        "gameurl": f"http://{HOST}:{PORT}/",
        "skills": saved.get("skills", []),
        "items": saved.get("items", {}),
        "achievements": saved.get("achievements", []),
    })
    return view


def _resource_response(module: str, action: str, form: dict, saved: dict) -> dict:
    """Build a tolerant success envelope for post-login initialization calls."""
    if action in ("load", "loadone", "skill", "loaditem"):
        _advance_guaji(saved)
    view = _state_view(saved)
    if module == "fight" and action == "boss":
        ident = _num((form.get("id") or ["1"])[0], 1)
        target = _find_row("boss", ident) or _find_row("monster", ident) or {"id": ident, "name": "offline monster", "zhp": 100, "zmp": 0}
        return {"b": 1, "t": "ok", "d": target, "boss": target, **target}
    if module == "fight" and action == "fight":
        ident = _num((form.get("id") or ["1"])[0], 1)
        target = _find_row("monster", ident) or _find_row("boss", ident) or {"id": ident, "zhp": 100, "item": ""}
        return _battle_response(saved, target, ident)
    if module == "fight" and action == "bosssd":
        ident = _num((form.get("id") or ["1"])[0], 1)
        target = _find_row("boss", ident) or _find_row("monster", ident) or {"id": ident, "zhp": 100, "item": ""}
        return _battle_response(saved, target, ident)
    if module == "fight" and action == "guaji":
        ident = _num((form.get("id") or ["1"])[0], 1)
        hh = saved.setdefault("hh", {})
        hh.update({"map": ident, "guajimap": ident, "started": True, "guaji": 1, "started_utc": datetime.now(timezone.utc).isoformat()})
        saved["character"]["map"] = ident
        return {"b": 1, "t": "ok", "d": hh, "hh": hh, "guaji": 1, "map": ident}
    if module == "fight" and action == "guajioff":
        reward = _advance_guaji(saved)
        hh = saved.setdefault("hh", {})
        hh.update({"started": False, "guaji": 0})
        return {"b": 1, "t": "ok", "d": reward, "result": reward, "guaji": 0}
    if module == "hh" and action == "guaji":
        ident = _num((form.get("id") or ["1"])[0], 1)
        hh = saved.setdefault("hh", {})
        hh.update({"map": ident, "guajimap": ident, "started": True, "guaji": 1, "started_utc": datetime.now(timezone.utc).isoformat()})
        return {"b": 1, "t": "ok", "d": hh, "hh": hh}
    if module == "hh" and action == "guajioff":
        reward = _advance_guaji(saved)
        saved.setdefault("hh", {}).update({"started": False, "guaji": 0})
        return {"b": 1, "t": "ok", "d": reward, "result": reward}
    if module == "user" and action == "help":
        help_data = {"id": int((form.get("id") or ["1"])[0] or 1), "list": []}
        return {"b": 1, "t": "ok", "d": help_data, "help": help_data}
    if module == "user" and action == "load":
        return {"b": 1, "t": "ok", "d": view, **view}
    if module == "achieve" and action == "loadsys":
        data = {"type": int((form.get("type") or ["1"])[0] or 1),
                "list": saved.get("achievements", []),
                "achievements": saved.get("achievements", [])}
        return {"b": 1, "t": "ok", "d": data, "list": data["list"]}
    if module == "achieve" and action == "load":
        data = {"type": int((form.get("type") or ["1"])[0] or 1),
                "list": saved.get("achievements", []),
                "achievements": saved.get("achievements", [])}
        return {"b": 1, "t": "ok", "d": data, "list": data["list"]}
    if module == "skill" and action == "skill":
        data = {"list": saved.get("skills", []), "skills": saved.get("skills", [])}
        return {"b": 1, "t": "ok", "d": data, "list": data["list"]}
    if module == "skill" and action == "wx":
        data = {"list": [], "wuxing": []}
        return {"b": 1, "t": "ok", "d": data, "list": []}
    if module == "item" and action == "loaditem":
        item_type = int((form.get("type") or ["1"])[0] or 1)
        items = saved.get("items", {})
        key = {1: "bag", 2: "equipment", 3: "warehouse"}.get(item_type, "bag")
        data = {"type": item_type, "list": items.get(key, []), "items": items.get(key, [])}
        return {"b": 1, "t": "ok", "d": data, "list": data["list"]}
    if module == "item" and action == "loadtop":
        data = {"page": int((form.get("page") or ["1"])[0] or 1), "list": []}
        return {"b": 1, "t": "ok", "d": data, "list": []}
    if module == "hh" and action == "loadone":
        data = dict(saved.get("hh", {}))
        return {"b": 1, "t": "ok", "d": data, **data}
    return {"b": 1, "t": "ok", "d": saved}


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
        module = (form.get("m") or [""])[0]
        action = (form.get("a") or [""])[0]
        username = (form.get("username") or ["jinggai"])[0]
        # The native client fetches a server catalog before login. Returning
        # the save object for this GET route makes its catalog parser fail.
        if self.command == "GET" and parts.path.rstrip("/") == "/mir.phpffffvffff":
            server = {
                "id": 5, "server": 5, "s": 5, "area": 5,
                "name": "单机一区", "areaname": "单机一区",
                "url": f"http://{HOST}:{PORT}/game/do.php",
                "gameurl": f"http://{HOST}:{PORT}/game/do.php",
                "state": 1, "status": 1, "ver": 1,
            }
            catalog = [server]
            response = {
                "b": 1, "t": "ok", "d": catalog, "data": catalog,
                "list": catalog, "server": catalog, "servers": catalog,
                "area": catalog, "areas": catalog,
            }
            payload = json.dumps(response, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(payload)
            print(f"server catalog GET {self.path} -> local area 5", flush=True)
            return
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
                saved["character"].update({
                    "name": name, "job": job, "sex": sex,
                    "userid": saved["character"].get("userid", 1),
                    "created_utc": saved["character"].get("created_utc", datetime.now(timezone.utc).isoformat()),
                })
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
                saved["character"]["area"] = saved["account"]["server"]
                saved["last_seen_utc"] = datetime.now(timezone.utc).isoformat()
                write_save(saved)
        else:
            saved = read_save()
            if MODE in ("full", "regfull", "md5reg"):
                saved["last_seen_utc"] = datetime.now(timezone.utc).isoformat()
                response = _resource_response(module, action, form, saved)
                write_save(saved)
            else:
                response = {"code": 0, "success": True, "msg": "local probe", "data": {}}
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
            write_save(normalize_save(json.loads(SAVE.read_text(encoding="utf-8"))))
        except json.JSONDecodeError:
            SAVE.rename(SAVE.with_name(f"save.corrupt-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"))
    else:
        write_save(_new_state())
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
