#!/usr/bin/env python3
"""Loopback-only API recorder and local save store for offline-client experiments.

The original client response schema is not available in the supplied files. Requests
are recorded and answered with a small JSON success envelope for protocol discovery.
"""
from __future__ import annotations

import json
import hashlib
import os
import secrets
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
DEFAULT_PORT = 9480
try:
    PORT = int(os.environ.get("OFFLINE_PORT", str(DEFAULT_PORT)) or DEFAULT_PORT)
except ValueError:
    PORT = DEFAULT_PORT
CATALOG_SERVER = int(os.environ.get("OFFLINE_SERVER", "1") or 1)
MODE = os.environ.get("OFFLINE_MODE", "md5tokens").strip().lower()
VARIANT = os.environ.get("OFFLINE_VARIANT", "default").strip().lower()
USER_VARIANT = os.environ.get("OFFLINE_USER_VARIANT", "").strip().lower()
USER_SHAPE = os.environ.get("OFFLINE_USER_SHAPE", "validlocal").strip().lower()
ACHIEVE_VARIANT = os.environ.get("OFFLINE_ACHIEVE", "native").strip().lower()
ASCII_JSON = os.environ.get("OFFLINE_ASCII", "1").strip().lower() in ("1", "true", "yes")
BOOTSTRAP_DONE = False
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
        "has_character": False,
        "account": {"username": "", "server": 1, "userid": 1},
        "character": {
            "name": "offlinehero", "job": 0, "sex": 0,
            "userid": 1, "area": 2, "areaname": "Offline",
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
    # Older saves stored the guaji "guajitime" as a plain number of seconds.
    # The native client expects the wall-clock start time text, exactly like
    # the live server ("2026-12-20 13:42:49").
    hh = base["hh"]
    if not isinstance(hh.get("guajitime"), str) or not hh.get("guajitime"):
        started_text = ""
        started = hh.get("started_utc")
        if hh.get("started"):
            try:
                started_text = _guaji_time_text(datetime.fromisoformat(started).astimezone())
            except (TypeError, ValueError):
                started_text = _guaji_time_text()
        hh["guajitime"] = started_text
    base["character"]["guajitime"] = hh.get("guajitime", "")
    if isinstance(data.get("items"), dict):
        base["items"].update(data["items"])
    for key in ("skills", "achievements"):
        if isinstance(data.get(key), list):
            base[key] = data[key]
    if "has_character" in data:
        base["has_character"] = bool(data.get("has_character"))
    elif isinstance(data.get("account"), dict) and str(data["account"].get("username") or "").strip():
        # Saves written before has_character existed only got a username after
        # a successful registration + login, so treat them as having a role.
        base["has_character"] = True
    if base.get("has_character") and not _valid_character_name(base.get("character", {}).get("name")):
        # Older builds accepted an empty name and saved it as a real
        # character.  The native client then crashed with error 4
        # ("数组成员引用下标必须大于等于1") while initializing the main
        # window.  Drop that broken character so the user can create it again.
        base["has_character"] = False
        base["character"]["name"] = ""
    base["version"] = max(int(base.get("version", 1) or 1), 2)
    return base


def _valid_character_name(name) -> bool:
    """Match the live server's role-name rule: 2-6 chars, no special chars."""
    if not isinstance(name, str):
        return False
    name = name.strip()
    if not 2 <= len(name) <= 6:
        return False
    return all(ch.isalnum() or "\u4e00" <= ch <= "\u9fff" for ch in name)


def _local_areas() -> list[dict]:
    """One local game area in the exact schema returned by the live server.

    The native client reads md5 + area from the first login response and only
    continues when area is a non-empty array.  A single entry also makes the
    client auto-select the area instead of opening an area chooser.
    """
    return [{
        "server": 1, "area": 2, "name": "本地一区",
        "class": "分区", "date": "2026-01-01 00:00:00",
    }]


def _new_login_token() -> str:
    """Session token accepted by the native client (live format: 70544.m<hex>)."""
    return f"70544.m{secrets.token_hex(8)}"


def _has_character(saved: dict) -> bool:
    return bool(saved.get("has_character"))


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


def _guaji_time_text(moment=None) -> str:
    """Human readable local start time, the format the live server sends as guajitime."""
    return (moment or datetime.now()).strftime("%Y-%m-%d %H:%M:%S")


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
        return {"count": 0, "exp": 0, "money": 0, "drop": [], "seconds": 0}
    now = datetime.now(timezone.utc)
    started = hh.get("started_utc")
    try:
        elapsed = max(0, int((now - datetime.fromisoformat(started)).total_seconds()))
    except (TypeError, ValueError):
        elapsed = 0
    elapsed = min(elapsed, 86400)
    count = elapsed // 10
    if count <= 0:
        return {"count": 0, "exp": 0, "money": 0, "drop": [], "seconds": 0}
    mp = _find_row("map", _num(hh.get("map"), 1)) or {}
    exp = _num(mp.get("exp"), 20) * count
    money = _num(mp.get("money"), 20) * count
    drops = []
    for _ in range(count):
        drops.extend(_drops(mp.get("item", ""), 1))
    _grant(saved, exp, money, drops)
    hh["started_utc"] = now.isoformat()
    hh["guajiseconds"] = _num(hh.get("guajiseconds")) + elapsed
    return {"count": count, "exp": exp, "money": money, "drop": drops, "seconds": elapsed}


def _guaji_reward_reply(saved: dict, reward: dict):
    """Build the native guajioff response pieces.

    The live server returns the newly obtained items in an ``item`` array
    (seat 101 = backpack) and a coloured ``t`` summary.  The client merges
    those rows into its backpack and prints the summary, so both are needed
    for a guaji session to actually show its drops.
    """
    hh = saved.get("hh", {})
    mp = _find_row("map", _num(hh.get("map"), 1)) or {}
    seconds = _num(reward.get("seconds"), 0)
    totals = {}
    for drop in reward.get("drop", []):
        itemid = _num(drop.get("itemid", drop.get("id")), 0)
        if itemid <= 0:
            continue
        totals[itemid] = totals.get(itemid, 0) + max(1, _num(drop.get("num"), 1))
    rows = []
    pieces = []
    for itemid, qty in totals.items():
        template = _find_row("item", itemid) or {}
        name = str(template.get("name") or f"物品{itemid}")
        pieces.append(f"{name}×{qty}")
        rows.append({
            "id": itemid, "itemid": itemid, "num": qty, "seat": 101,
            "xhp": 0, "xmp": 0, "x1": 0, "x2": 0, "x3": 0, "x4": 0,
            "x5": 0, "x6": 0, "slvl": 0, "g1": 0, "g2": 0,
        })
    count = _num(reward.get("count"), 0)
    if count <= 0:
        text = "挂机时间太短，没有获得任何道具。"
    else:
        pieces.extend([
            f"金币×{_num(reward.get('money'), 0)}",
            f"经验×{_num(reward.get('exp'), 0)}",
        ])
        text = (
            "<黄>收益结算：<白>你在【<绿>" + str(mp.get("name", "未知地图")) + "<白>】,"
            f"奋战了 {seconds // 3600}时{(seconds % 3600) // 60:02d}分{seconds % 60:02d}秒。"
            f"消灭了{count}个怪物。获得:<绿> " + "  ".join(pieces) + " "
        )
    return rows, text


def _guaji_start_status(saved: dict) -> dict:
    """The native client only changes its guaji UI when the response carries
    a `user` object (captured from the live server):
    {"user":{"guajimap":2,"guaji":1,"guajitime":"YYYY-MM-DD HH:MM:SS"},"b":1,"t":"..."}
    A response without `user` just prints `t` in chat, which looked like the
    button did nothing.  Send the full refreshed user object so the client
    updates its state label, timer and map panel."""
    user, _data = _native_user_payload(saved)
    hh = saved.get("hh", {})
    user.update({
        "guaji": _num(hh.get("guaji", 0)),
        "guajimap": _num(hh.get("guajimap", hh.get("map", 0))),
        "guajitime": str(hh.get("guajitime", "") or ""),
    })
    return user


def _state_view(saved: dict) -> dict:
    """Expose the aliases used by different client builds."""
    character = saved.get("character", {})
    account = saved.get("account", {})
    view = dict(character)
    view.update({
        "username": account.get("username", ""),
        "userid": character.get("userid", account.get("userid", 1)),
        "area": character.get("area", account.get("server", 5)),
        "areaname": character.get("areaname", "Offline"),
        "ver": 1,
        "gameurl": f"http://{HOST}:{PORT}/",
        "skills": saved.get("skills", []),
        "items": saved.get("items", {}),
        "achievements": saved.get("achievements", []),
    })
    return view


def _native_user_payload(saved: dict) -> tuple[dict, dict]:
    """Shape the user/load response like the original server response."""
    c = saved.get("character", {})
    a = saved.get("account", {})
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    level = _num(c.get("level", c.get("gamelvl", 1)), 1)
    user = {
        "name": c.get("name", "offlinehero"), "jobset": _num(c.get("job", 0)),
        "job": _num(c.get("job", 0)), "sex": _num(c.get("sex", 0)),
        "job1": _num(c.get("job", 0)), "sex1": _num(c.get("sex", 0)),
        "job2": 0, "sex2": 0, "job3": 0, "sex3": 0,
        "lvl": level, "vipdate": "", "met": 0, "dj": 0, "title": 0,
        "jf": 0, "exp": _num(c.get("exp", 0)), "exptwo": 0, "cbexp": 0,
        "money": _num(c.get("gold", c.get("qian", 0))),
        "qian": _num(c.get("gold", c.get("qian", 0))),
        "gold": _num(c.get("gold", c.get("qian", 0))), "goldlog": 0,
        "tggold": 0, "redbag": 0, "war": 0, "vip": "", "rep": 0,
        "w0": 0, "w1": 0, "w2": 0, "w3": 0, "w4": 0, "w5": 0,
        "zhp": _num(c.get("hp", c.get("maxhp", 30)), 30),
        "zmp": _num(c.get("mp", c.get("maxmp", 25)), 25),
        "za1": _num(c.get("za1", 0)), "za2": _num(c.get("za2", 1), 1),
        "zb1": _num(c.get("zb1", 0)), "zb2": _num(c.get("zb2", 0)),
        "zc1": _num(c.get("zc1", 0)), "zc2": _num(c.get("zc2", 0)),
        "zd1": _num(c.get("zd1", 0)), "zd2": _num(c.get("zd2", 0)),
        "ze1": _num(c.get("ze1", 0)), "ze2": _num(c.get("ze2", 0)),
        "zf1": _num(c.get("zf1", 0)), "speed": _num(c.get("speed", 0)),
        "guaji": _num(saved.get("hh", {}).get("guaji", 0)),
        "guajimap": _num(saved.get("hh", {}).get("map", c.get("map", 0))),
        "guajitime": str(saved.get("hh", {}).get("guajitime", "") or ""),
        "set_xishu": 0, "set_xingyun": 0, "set_fujia": 0, "signnum": 0,
        "map": _num(c.get("map", 0)), "mapboss": 0, "taskid": 0,
        "hj_num": 0, "hj_lvl": 0, "hj_top": 0, "mj_num": 0, "mj_lvl": 0,
        "mj_top": 0, "yb_num": _num(c.get("yuanbao", 0)), "yb_djnum": 0,
        "jy": 0, "wk_lvl": 0, "ku": 0, "pknum": 0, "bxnum": 0,
        "bt_num": 0, "id": _num(c.get("userid", a.get("userid", 1)), 1),
        "server": _num(a.get("server", 5), 5),
        "area": _num(c.get("area", a.get("server", 5)), 5),
        "lastlogintime": now, "vipguaji": 24, "severtime": now,
        "redbagon": "ON", "t": "",
    }
    data = {
        "qqqun": 48942399, "server": user["server"], "ver": 3.1,
        "exp": 5, "payurl": f"http://{HOST}:{PORT}/pay?id={user['id']}",
        "payurlpt": "", "talk": 60, "hj_exp": 2, "gamelvl": 10,
        "areaname": c.get("areaname", "Offline"), "area": user["area"],
    }
    if USER_SHAPE in ("online", "valid", "validlocal"):
        valid_id = 74520 if USER_SHAPE == "online" else 100001
        user.update({
            "id": valid_id, "server": 1, "area": 2,
        })
        data.update({"server": 1, "area": 2, "areaname": "Offline" if USER_SHAPE == "validlocal" else "online"})
    if USER_SHAPE in ("online", "validstats"):
        user.update({
            "jobset": 1, "job": 1, "sex": 1, "job1": 1, "sex1": 1,
            "exp": 0, "money": 0, "qian": 0, "gold": 0,
            "zhp": 30, "zmp": 25, "za1": 0, "za2": 1,
            "id": 74520 if USER_SHAPE == "online" else 100001, "server": 1, "area": 2,
        })
        data.update({"server": 1, "area": 2, "areaname": "online"})
    if USER_SHAPE == "validlocal":
        user.update({
            "jobset": 1, "job": 1, "sex": 1, "job1": 1, "sex1": 1,
            "zhp": max(30, _num(c.get("hp", 30))),
            "zmp": max(25, _num(c.get("mp", 25))),
            "za1": 0, "za2": max(1, _num(c.get("za2", 1))),
        })
    return user, data


def _native_achievements(class_id: int | None = None) -> list[dict]:
    rows = game_data().get("achieve", [])
    if ACHIEVE_VARIANT == "empty":
        return []
    if class_id is not None:
        rows = [row for row in rows if _num(row.get("class")) == class_id]
    if ACHIEVE_VARIANT in ("one", "first"):
        rows = rows[:1]
    elif ACHIEVE_VARIANT in ("six", "first6"):
        rows = rows[:6]
    elif ACHIEVE_VARIANT in ("ten", "first10"):
        rows = rows[:10]
    out = []
    for row in rows:
        item = dict(row)
        for key in ("id", "class", "cid", "type", "num"):
            if key in item:
                item[key] = _num(item.get(key))
        out.append(item)
    return out


def _native_top_items() -> list[dict]:
    """Return the eight rows the native client allocates for the top-item panel."""
    rows = []
    names = ["离线榜首", "离线勇者", "挂机达人", "本地战神"]
    for index in range(8):
        rows.append({
            "id": 90000000 + index, "userid": 1,
            "itemid": 641 if index < 4 else 643, "num": 1,
            "seat": 501 + index, "binding": 0, "suo": 0,
            "xhp": 0, "xmp": 0, "x1": 0, "x2": 0,
            "x3": 0, "x4": 0, "x5": 0, "x6": 0,
            "slvl": 0, "g1": index + 1, "g2": 50,
            "sc": 100, "job": 1 + (index % 3),
            "sex": 1 + (index % 2), "name": names[index % len(names)],
        })
    return rows


def _native_talk() -> list[dict]:
    return [
        {"n": 5, "t": "欢迎进入离线传奇，祝游戏愉快"},
        {"n": 5, "t": "本地模式已启用，聊天内容保存在本机"},
        {"userid": 0, "n": 0, "t": "系统：挂机战斗会自动获得经验和金币"},
        {"userid": 0, "n": 0, "t": "系统：背包和装备数据会写入离线存档"},
        {"userid": 0, "n": 0, "t": "系统：可在地图界面开始或停止挂机"},
        {"userid": 0, "n": 0, "t": "系统：祝你好运！"},
    ]


def _client_item_rows(rows: list[dict], seat_value: int | None = None) -> list[dict]:
    """Give bag rows the shape the native client's item handler expects.

    The native response parser only accepts items carrying a ``seat`` /
    container id; rows without one were silently ignored, so every guaji
    drop was written to save.json but never appeared in the backpack UI.
    For ``item&a=loaditem&type=1`` the backpack is container ``101`` (not a
    1-based slot index - seat 1..60 belongs to a different 13-slot holder
    and overflows it).
    """
    out = []
    for index, row in enumerate(rows or [], 1):
        item = dict(row)
        seat = _num(item.get("seat"), 0)
        if seat <= 0 and seat_value is not None:
            seat = seat_value
        item["seat"] = seat
        item.setdefault("itemid", _num(item.get("id"), 0))
        item.setdefault("id", item["itemid"])
        item.setdefault("num", _num(item.get("count"), 1) or 1)
        item.setdefault("count", _num(item.get("num"), 1) or 1)
        out.append(item)
    return out


EQUIPMENT_SEATS = {
    "武器": [1], "衣服": [2], "头盔": [3], "项链": [4], "勋章": [5],
    "手镯": [6, 7], "戒指": [8, 9], "杂物": [10], "腰带": [11],
    "靴子": [12], "宝石": [13], "石头": [13],
}
EQUIPMENT_STAT_FIELDS = {
    "a1": "za1", "a2": "za2", "b1": "zb1", "b2": "zb2",
    "c1": "zc1", "c2": "zc2", "d1": "zd1", "d2": "zd2",
    "e1": "ze1", "e2": "ze2", "f1": "zf1",
}


def _apply_equipment_stats(saved: dict, template: dict, sign: int = 1) -> None:
    """Add (sign=1) or remove (sign=-1) an equipment's stat bonuses."""
    c = saved["character"]
    for source, target in EQUIPMENT_STAT_FIELDS.items():
        value = _num(template.get(source), 0)
        if value:
            c[target] = _num(c.get(target), 0) + sign * value
    for source, target in (("hp", "maxhp"), ("mp", "maxmp")):
        value = _num(template.get(source), 0)
        if value:
            c[target] = max(1, _num(c.get(target), 1) + sign * value)
            if target == "maxhp":
                c["hp"] = max(1, min(c[target], _num(c.get("hp"), c[target]) + max(0, sign * value)))
            else:
                c["mp"] = max(0, min(c[target], _num(c.get("mp"), c[target]) + max(0, sign * value)))


def _add_bag_item(saved: dict, itemid: int, qty: int = 1) -> None:
    if itemid <= 0 or qty <= 0:
        return
    bag = saved.setdefault("items", {}).setdefault("bag", [])
    row = next((x for x in bag if _num(x.get("id", x.get("itemid"))) == itemid), None)
    if row is None:
        bag.append({"id": itemid, "itemid": itemid, "num": qty, "count": qty})
    else:
        row["num"] = _num(row.get("num", row.get("count")), 0) + qty
        row["count"] = row["num"]


def _equipment_update_row(itemid: int, seat: int) -> dict:
    """Full inline equipment row expected by the native 'item' handler."""
    row = {"id": itemid, "itemid": itemid, "num": 1, "count": 1, "seat": seat,
           "xhp": 0, "xmp": 0, "x1": 0, "x2": 0, "x3": 0, "x4": 0,
           "x5": 0, "x6": 0, "slvl": 0, "g1": 0, "g2": 0}
    return row


def _use_item(saved: dict, form: dict) -> dict:
    """Handle m=item&a=yong: equip gear or read a skill book.

    The live response carries inline ``item`` mutations.  Bag decrements are
    sent as {"id": ..., "seat": 101, "num": -1}; equipment additions use its
    equipment-slot seat (1..13) and the client merges both into its views.
    """
    items = saved.setdefault("items", {})
    bag = items.setdefault("bag", [])
    ident = _num((form.get("id") or ["0"])[0], 0)
    row = next((x for x in bag if _num(x.get("id", x.get("itemid"))) == ident), None)
    if row is None:
        row = next((x for x in bag if _num(x.get("itemid")) == ident), None)
    if row is None:
        return {"b": 0, "t": "物品不存在或数量不足"}
    qty = max(1, _num((form.get("num") or ["1"])[0], 1))
    have = _num(row.get("num", row.get("count")), 0)
    if have < qty:
        return {"b": 0, "t": "物品不存在或数量不足"}
    itemid = _num(row.get("itemid", row.get("id")), ident)
    template = _find_row("item", itemid) or {}
    aclass = str(template.get("aclass") or "")
    bclass = str(template.get("bclass") or "")
    c = saved["character"]
    updates = []
    if aclass == "装备":
        need_level = _num(template.get("lvl"), 1)
        if need_level > _num(c.get("level"), 1):
            return {"b": -1, "t": "等级太低无法使用"}
        sex_need = _num(template.get("cclass"), 0)
        if sex_need in (1, 2) and _num(c.get("sex"), 0) in (1, 2) and sex_need != _num(c.get("sex"), 0):
            return {"b": -1, "t": "性别不符，无法使用"}
        seat_candidates = EQUIPMENT_SEATS.get(bclass, [10])
        equips = items.setdefault("equipment", [])
        seat = next((s for s in seat_candidates
                     if not any(_num(x.get("seat")) == s for x in equips)), None)
        replaced = None
        if seat is None:
            seat = seat_candidates[0]
            replaced = next((x for x in equips if _num(x.get("seat")) == seat), None)
        if replaced is not None:
            old_id = _num(replaced.get("itemid", replaced.get("id")), 0)
            old_tpl = _find_row("item", old_id) or {}
            _apply_equipment_stats(saved, old_tpl, -1)
            equips.remove(replaced)
            _add_bag_item(saved, old_id, _num(replaced.get("num"), 1) or 1)
            updates.append({"id": old_id, "seat": 101, "num": _num(replaced.get("num"), 1) or 1})
        row["num"] = have - qty
        row["count"] = row["num"]
        if row["num"] <= 0:
            bag.remove(row)
        updates.append({"id": ident, "seat": 101, "num": -qty})
        new_row = _equipment_update_row(itemid, seat)
        equips.append(new_row)
        _apply_equipment_stats(saved, template, 1)
        updates.append(dict(new_row))
        return {"b": 1, "t": "穿装备成功", "item": updates,
                "user": _guaji_start_status(saved)}
    if bclass == "技能":
        skill_id = _num(template.get("hp"), 0)
        if skill_id > 0:
            skills = saved.setdefault("skills", [])
            existing = next((s for s in skills
                             if _num(s.get("skillid", s.get("id"))) == skill_id), None)
            if existing is None:
                existing = {"skillid": skill_id, "id": skill_id, "lvl": 0,
                            "name": template.get("name", "")}
                skills.append(existing)
            existing["lvl"] = _num(existing.get("lvl"), 0) + qty
            row["num"] = have - qty
            row["count"] = row["num"]
            if row["num"] <= 0:
                bag.remove(row)
            updates.append({"id": ident, "seat": 101, "num": -qty})
            return {"b": 1, "item": updates, "skill": skills,
                    "user": _guaji_start_status(saved),
                    "t": f"使用成功：{template.get('name', '技能')}提升至{existing['lvl']}级"}
    return {"b": 1, "t": "该物品暂时无法使用，未消耗"}


def _resource_response(module: str, action: str, form: dict, saved: dict) -> dict:
    """Build a tolerant success envelope for post-login initialization calls."""
    # Some client builds only advance when the initialization endpoint keeps
    # the original server's generic response shape.  This probe mode is kept
    # explicit so the normal local state responses remain available.
    global BOOTSTRAP_DONE
    bootstrap_mode = VARIANT in ("generic", "boot")
    if bootstrap_mode and not BOOTSTRAP_DONE:
        if module == "item" and action == "loadtop":
            BOOTSTRAP_DONE = True
        return {"code": 0, "success": True, "msg": "local probe", "data": {}}
    if VARIANT == "hybrid" and ((module, action) in {
            ("user", "help"), ("achieve", "loadsys"), ("achieve", "load")}):
        return {"code": 0, "success": True, "msg": "local probe", "data": {}}
    if action in ("load", "loadone", "skill", "loaditem"):
        _advance_guaji(saved)
    view = _state_view(saved)
    if module == "user" and action == "load" and USER_VARIANT:
        if USER_VARIANT == "generic":
            return {"code": 0, "success": True, "msg": "local probe", "data": {}}
        if USER_VARIANT == "state_flat":
            return {"code": 0, "success": True, "msg": "local probe", "data": view}
        if USER_VARIANT == "state_d":
            return {"code": 0, "success": True, "msg": "local probe", "data": {"d": view}}
        if USER_VARIANT == "b_state":
            return {"b": 1, "t": "ok", "d": view, **view}
        if USER_VARIANT == "b_data":
            return {"b": 1, "t": "ok", "data": view}
        if USER_VARIANT == "b_state_min":
            return {"b": 1, "d": view}
        if USER_VARIANT == "flat":
            return view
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
        started_utc = datetime.now(timezone.utc).isoformat()
        hh.update({"map": ident, "guajimap": ident, "started": True, "guaji": 1,
                   "started_utc": started_utc, "guajitime": _guaji_time_text()})
        saved["character"]["map"] = ident
        return {"b": 1, "t": "挂机成功", "user": _guaji_start_status(saved),
                "d": hh, "hh": hh, "guaji": 1, "guajimap": ident, "map": ident}
    if module == "fight" and action == "guajioff":
        reward = _advance_guaji(saved)
        hh = saved.setdefault("hh", {})
        hh.update({"started": False, "guaji": 0})
        reward_items, reward_text = _guaji_reward_reply(saved, reward)
        return {"b": 1, "t": reward_text, "user": _guaji_start_status(saved),
                "item": reward_items, "d": reward, "result": reward, "guaji": 0}
    if module == "hh" and action == "guaji":
        ident = _num((form.get("id") or ["1"])[0], 1)
        hh = saved.setdefault("hh", {})
        hh.update({"map": ident, "guajimap": ident, "started": True, "guaji": 1,
                   "started_utc": datetime.now(timezone.utc).isoformat(), "guajitime": _guaji_time_text()})
        return {"b": 1, "t": "挂机成功", "user": _guaji_start_status(saved), "d": hh, "hh": hh}
    if module == "hh" and action == "guajioff":
        reward = _advance_guaji(saved)
        saved.setdefault("hh", {}).update({"started": False, "guaji": 0})
        reward_items, reward_text = _guaji_reward_reply(saved, reward)
        return {"b": 1, "t": reward_text, "user": _guaji_start_status(saved),
                "item": reward_items, "d": reward, "result": reward}
    if module == "user" and action == "help":
        help_text = (
            "offline help<br>ordinary wash can rearrange equipment coefficients.<br><br>"
            "Use gold for ordinary wash; special wash uses yuanbao.<br><br>"
            "Please check your balance before washing equipment."
        )
        return {"b": 1, "t": help_text}
    if module == "user" and action == "talk":
        return {"talk": _native_talk(), "date": int(time.time()),
                "data": {"gameurl": f"http://{HOST}:{PORT}/"}, "b": 1}
    if module == "user" and action == "getgold":
        character = saved.get("character", {})
        gold = _num(character.get("gold", character.get("qian", 0)))
        return {"user": {"wk_lvl": 0, "qian": gold, "gold": gold,
                             "redbag": 0, "goldlog": 0},
                "b": 1, "t": "offline refresh"}
    if module == "user" and action == "load":
        native_user, native_data = _native_user_payload(saved)
        return {"user": native_user, "data": native_data, "b": 1}
    if module == "achieve" and action == "loadsys":
        requested_class = _num((form.get("type") or ["1"])[0] or 1, 1)
        all_achieve = _native_achievements(requested_class)
        if VARIANT == "achievefull":
            return {"b": 1, "t": "ok", "d": all_achieve, "list": all_achieve,
                    "sysachieve": all_achieve, "achieve": all_achieve, "data": all_achieve}
        return {"sysachieve": all_achieve, "b": 1}
    if module == "achieve" and action == "load":
        requested_class = _num((form.get("type") or ["1"])[0] or 1, 1)
        all_achieve = _native_achievements(requested_class)
        if VARIANT == "achievefull":
            return {"b": 1, "t": "ok", "d": all_achieve, "list": all_achieve,
                    "sysachieve": all_achieve, "achieve": all_achieve, "data": all_achieve}
        return {"achieve_type": int((form.get("type") or ["1"])[0] or 1),
                "achieve_cid": 0, "b": 1}
    if module == "skill" and action == "skill":
        return {"skill": saved.get("skills", []), "b": 1}
    if module == "skill" and action == "lvup":
        skill_id = _num((form.get("id") or ["0"])[0], 0)
        qty = max(1, _num((form.get("num") or ["1"])[0], 1))
        skills = saved.setdefault("skills", [])
        existing = next((s for s in skills
                         if _num(s.get("skillid", s.get("id"))) == skill_id), None)
        if existing is None:
            return {"b": -1, "t": "无此技能"}
        existing["lvl"] = _num(existing.get("lvl"), 0) + qty
        return {"b": 1, "t": f"技能升级成功：{existing.get('name', '技能')}升至{existing['lvl']}级",
                "skill": skills, "user": _guaji_start_status(saved)}
    if module == "skill" and action == "wx":
        return {"skill": [], "user": {"xldate": "", "wxexp": 0}, "b": 1}
    if module == "item" and action == "loaditem":
        item_type = int((form.get("type") or ["1"])[0] or 1)
        items = saved.get("items", {})
        # Live protocol: type 1 = backpack, 2 = warehouse, 3 = equipped gear.
        key = {1: "bag", 2: "warehouse", 3: "equipment"}.get(item_type)
        rows = items.get(key, []) if key else []
        seat_value = 101 if item_type == 1 else None
        payload = {"item": _client_item_rows(rows, seat_value), "b": 1}
        if item_type == 1 and not rows:
            payload["user"] = {"item102": "\u65e0"}
        return payload
    if module == "item" and action == "yong":
        return _use_item(saved, form)
    if module == "item" and action == "loadtop":
        data = {"page": int((form.get("page") or ["1"])[0] or 1), "list": []}
        if VARIANT in ("generic", "boot"):
            BOOTSTRAP_DONE = True
        return {"topitem": _native_top_items(), "user": {"exptwo": 0}, "b": 1}
    if module == "hh" and action == "loadone":
        return {"b": 1}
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
                "id": CATALOG_SERVER, "server": CATALOG_SERVER, "s": CATALOG_SERVER, "area": CATALOG_SERVER,
                "name": "Offline", "areaname": "Offline",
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
            payload = json.dumps(response, ensure_ascii=ASCII_JSON).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(payload)
            print(f"server catalog GET {self.path} -> local area {CATALOG_SERVER}", flush=True)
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
                print(f"PROXY_RESPONSE {payload[:1000]!r}", flush=True)
                response = None
            except Exception as exc:
                payload = json.dumps({"b": -1, "t": str(exc)}, ensure_ascii=False).encode("utf-8")
                response = None
        elif action == "reg":
            # Character creation follows the accepted login envelope.  Keep
            # the response small for protocol probing, with a richer variant
            # available when the client expects account/character metadata.
            name = ((form.get("name") or ["offlinehero"])[0] or "").strip()
            job = _num((form.get("job") or ["0"])[0], 0)
            sex = _num((form.get("sex") or ["0"])[0], 0)
            invalid_name = MODE in ("md5tokens", "md5reg", "md5full") and not _valid_character_name(name)
            if invalid_name:
                # Reject before writing the save.  The old code stored an
                # empty-name character and returned b=1, which crashed the
                # native client on the following initialization requests.
                response = {"b": -1, "t": "角色名不合法，长度在2-6之间不能有特殊字符。"}
            elif MODE == "regb0":
                response = {"b": 0, "t": "ok"}
            elif MODE == "regbm1":
                response = {"b": -1, "t": "ok"}
            elif MODE in ("regb1", "full", "md5reg", "md5tokens"):
                response = {"b": 1}
            elif MODE == "regfull":
                response = {"b": 1, "t": "ok", "u": "jinggai", "s": 5,
                            "v": 1, "d": {"name": name, "job": job, "sex": sex},
                "gameurl": f"http://{HOST}:{PORT}/",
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
                saved["has_character"] = True
                saved["last_seen_utc"] = datetime.now(timezone.utc).isoformat()
                write_save(saved)
        elif module == "account" and action == "login" and MODE == "md5tokens":
            # Native login stage 1.  Response schema was captured from the
            # live server: md5 + non-empty area[] (+ optional b/t/data).
            # Without area[] the client pops up
            # "获取服务器信息出错，请稍后再试！".
            saved = read_save()
            server_id = _num((form.get("server") or ["1"])[0], 1) or 1
            saved["account"].update({"username": username, "server": server_id})
            saved["last_seen_utc"] = datetime.now(timezone.utc).isoformat()
            write_save(saved)
            response = {
                "md5": _new_login_token(),
                "area": _local_areas(),
                "data": {"gameurl": f"http://{HOST}:{PORT}/"},
                "b": 1, "t": "登录成功",
            }
        elif module == "account" and action == "register" and MODE == "md5tokens":
            saved = read_save()
            saved["account"]["username"] = username
            saved["last_seen_utc"] = datetime.now(timezone.utc).isoformat()
            write_save(saved)
            response = {"b": 1, "t": "注册成功"}
        elif module == "login" and action in ("login", "goarea") and MODE == "md5tokens":
            # Native login stage 2: the client sends back the chosen area
            # code and the session token.  The live server answers either
            # "请创建角色" (no role yet) or "登录成功" + data.updata/upurl.
            saved = read_save()
            saved["account"]["username"] = saved["account"].get("username") or username
            saved["last_seen_utc"] = datetime.now(timezone.utc).isoformat()
            write_save(saved)
            token = _new_login_token()
            if _has_character(saved):
                response = {
                    "md5": token, "b": 1, "t": "登录成功",
                    "data": {"upurl": f"http://{HOST}:{PORT}/updata1.txt?r=1", "updata": 0},
                }
            else:
                response = {"md5": token, "b": 1, "t": "请创建角色"}
        elif action in ("login", "goarea"):
            if MODE.startswith("b") and MODE[1:].lstrip("-").isdigit():
                response = {"b": int(MODE[1:])}
            elif MODE == "success":
                response = {"b": 1, "account": {"username": (form.get("username") or [""])[0]}, "server": 5}
            elif MODE in ("md5", "md5reg", "md5full", "md5tokens"):
                seed = "|".join((form.get(k) or [""])[0] for k in ("username", "password", "val", "var", "t", "server"))
                response = {"b": 1, "t": "ok", "md5": hashlib.md5(seed.encode()).hexdigest()}
                if MODE == "md5tokens":
                    response.update({"val": "localval", "ku": "localku"})
                if MODE == "md5full":
                    response.update({"u": username, "s": 5, "v": 1, "val": "localval", "ku": "localku",
                                     "url": f"http://{HOST}:{PORT}/game/do.php",
                                     "gameurl": f"http://{HOST}:{PORT}/", "area": 5,
                                     "areaname": "Offline", "userid": 1, "username": username,
                                     "server": 5, "d": {}})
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
                saved["character"]["area"] = 2
                saved["last_seen_utc"] = datetime.now(timezone.utc).isoformat()
                write_save(saved)
        else:
            saved = read_save()
            if MODE in ("full", "regfull", "md5reg", "md5tokens"):
                saved["last_seen_utc"] = datetime.now(timezone.utc).isoformat()
                response = _resource_response(module, action, form, saved)
                write_save(saved)
            else:
                response = {"code": 0, "success": True, "msg": "local probe", "data": {}}
        if response is not None:
            payload = json.dumps(response, ensure_ascii=ASCII_JSON).encode("utf-8")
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
