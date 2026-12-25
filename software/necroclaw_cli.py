#!/usr/bin/env python3
"""Minimal CLI client for driving a real NecroClaw ESP32 or local simulator over Wi-Fi/HTTP.

Examples:
  python software/necroclaw_cli.py status
  python software/necroclaw_cli.py join sam
  python software/necroclaw_cli.py move right --user sam
  python software/necroclaw_cli.py drop --user sam
  python software/necroclaw_cli.py --url http://necroclaw.local --key YOUR_KEY home
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request


def req(base: str, method: str, path: str, key: str = "", body: dict | None = None) -> tuple[int, str]:
    url = base.rstrip("/") + path
    headers = {}
    data = None
    if key:
        headers["X-API-Key"] = key
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode("utf-8")
    r = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(r, timeout=5) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", errors="replace")


def main() -> int:
    ap = argparse.ArgumentParser(description="NecroClaw Wi-Fi/HTTP CLI")
    ap.add_argument("--url", default="http://127.0.0.1:8080", help="Target NecroClaw base URL")
    ap.add_argument("--key", default="", help="X-API-Key header for auth-protected endpoints")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status")
    sub.add_parser("winners")
    sub.add_parser("home")
    sub.add_parser("estop")
    sub.add_parser("clear")

    p_j = sub.add_parser("join")
    p_j.add_argument("user")

    p_m = sub.add_parser("move")
    p_m.add_argument("dir", choices=["left", "right", "forward", "back"])
    p_m.add_argument("--user", default="operator")

    p_d = sub.add_parser("drop")
    p_d.add_argument("--user", default="operator")

    p_c = sub.add_parser("config")
    p_c.add_argument("--drop-mm", type=float)
    p_c.add_argument("--grip-ma", type=int)
    p_c.add_argument("--step-mm", type=float)
    p_c.add_argument("--turn-seconds", type=int)

    a = ap.parse_args()
    if a.cmd == "status":
        code, txt = req(a.url, "GET", "/api/v1/status", a.key)
    elif a.cmd == "winners":
        code, txt = req(a.url, "GET", "/api/v1/winners", a.key)
    elif a.cmd == "home":
        code, txt = req(a.url, "POST", "/api/v1/home", a.key, {})
    elif a.cmd == "estop":
        code, txt = req(a.url, "POST", "/api/v1/estop", a.key, {})
    elif a.cmd == "clear":
        code, txt = req(a.url, "POST", "/api/v1/queue/clear", a.key, {})
    elif a.cmd == "join":
        code, txt = req(a.url, "POST", "/api/v1/queue/join", a.key, {"user": a.user})
    elif a.cmd == "move":
        code, txt = req(a.url, "POST", "/api/v1/move", a.key, {"user": a.user, "dir": a.dir})
    elif a.cmd == "drop":
        code, txt = req(a.url, "POST", "/api/v1/drop", a.key, {"user": a.user})
    elif a.cmd == "config":
        body = {}
        if a.drop_mm is not None:
            body["drop_mm"] = a.drop_mm
        if a.grip_ma is not None:
            body["grip_ma"] = a.grip_ma
        if a.step_mm is not None:
            body["step_mm"] = a.step_mm
        if a.turn_seconds is not None:
            body["turn_seconds"] = a.turn_seconds
        code, txt = req(a.url, "POST", "/api/v1/config", a.key, body)
    else:
        return 2

    print(txt)
    return 0 if 200 <= code < 300 else 1


if __name__ == "__main__":
    raise SystemExit(main())
