#!/usr/bin/env python3
"""Create an offline-routed copy of the original client without editing it."""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "game.exe"
OUTPUT = HERE / "game_offline.exe"
MANIFEST = HERE / "patch_manifest.json"
EXPECTED_SHA256 = "e8d70078fce5acce2efc6622454fd52e53440c1c36d1121713e9cecbe33bec18"
LOCAL_PORT = int(os.environ.get("OFFLINE_PORT", "9480") or "9480")
LOCAL_BASE = f"http://127.0.0.1:{LOCAL_PORT}/".encode("ascii")
SERVER_CATALOG = f"http://127.0.0.1:{LOCAL_PORT}/mir.phpffffvffff".encode("ascii")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def replace_once(data: bytearray, old: bytes, new: bytes, expected: int, label: str) -> int:
    count = data.count(old)
    if count != expected:
        raise RuntimeError(f"{label}: expected {expected} occurrence(s), found {count}; refusing to patch")
    if len(new) > len(old):
        raise RuntimeError(f"{label}: replacement does not fit in the original string slot")
    padded = new + b"\0" * (len(old) - len(new))
    data[:] = data.replace(old, padded)
    return count


def main() -> None:
    original = SOURCE.read_bytes()
    digest = sha256(original)
    if digest != EXPECTED_SHA256:
        raise SystemExit(f"Unexpected game.exe SHA-256 {digest}; no patch was written")

    patched = bytearray(original)
    edits = {
        "primary resource base": replace_once(
            patched, b"http://mir.uuuyx.com/mir/", LOCAL_BASE, 1, "primary resource base"
        ),
        # The executable stores these fallback URLs as one adjacent string.
        # Replacing each host independently creates an invalid concatenated URL.
        "server-discovery fallback list": replace_once(
            patched,
            b"http://base.uuuyx.com/mir.phpffffvffffhttp://base.uuusg.com/mir.phpffffvffff",
            SERVER_CATALOG,
            1,
            "server-discovery fallback list",
        ),
    }
    OUTPUT.write_bytes(patched)
    MANIFEST.write_text(
        json.dumps(
            {
                "source": SOURCE.name,
                "source_sha256": digest,
                "output": OUTPUT.name,
                "output_sha256": sha256(patched),
                "local_base": LOCAL_BASE.decode("ascii"),
                "server_catalog": SERVER_CATALOG.decode("ascii"),
                "replacements": edits,
                "created_utc": datetime.now(timezone.utc).isoformat(),
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"Wrote {OUTPUT.name}; source preserved ({digest})")
    print(f"Patched SHA-256: {sha256(patched)}")
    print(f"Routes embedded HTTP base URLs to 127.0.0.1:{LOCAL_PORT}.")


if __name__ == "__main__":
    main()
