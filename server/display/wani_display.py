#!/usr/bin/env python3
"""wani-display — 自宅サーバーのタッチディスプレイのバックライトを時刻で切り替える小さな制御(標準ライブラリのみ)。

  - 夜間(既定 23:00〜06:30)はバックライトを減光(dim)または消灯(off)、朝に元の明るさへ戻す。
  - 手動切替: auto(時刻で自動) / on(常時点灯) / dim(減光) / off(消灯)
  - タッチで一時復帰: 夜間・手動の減光/消灯中に /wake を呼ぶと wake_seconds(既定180秒)だけ点灯し、その後もとの状態へ戻る。
  - サーバー処理(Docker等)には一切触れない。触るのは /sys/class/backlight/*/{brightness,bl_power} だけ。

使い方:
  wani_display.py daemon              # 常駐(時刻切替 + 127.0.0.1:8095 の小さなHTTP。systemd userで動かす)
  wani_display.py status [--json]
  wani_display.py set auto|on|dim|off # 手動切替(daemonが無くても1回適用する)
  wani_display.py wake                # 一時復帰
  wani_display.py apply [--dry-run]   # 今の状態を1回適用(--dry-run は何も書かず、やることだけ表示)
  wani_display.py check               # 権限・バックライトの有無を確認(書き込みはしない)

設定: ~/.config/wani-display/config.json (無ければ既定)。例は config.example.json。
状態: ~/.local/state/wani-display/state.json (mode / 元の明るさ / 一時復帰の期限)。
環境変数 WANI_DISPLAY_CONFIG / WANI_DISPLAY_STATE / WANI_BACKLIGHT_DIR で場所を差し替えられる(テスト用)。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

MODES = ("auto", "on", "dim", "off")
DEFAULTS = {
    "night_start": "23:00",       # 夜間の開始(この時刻から)
    "night_end": "06:30",         # 夜間の終了(この時刻に戻す)
    "night_action": "dim",        # 夜間の動作: dim(減光) | off(消灯)
    "dim_percent": 3,             # 減光時の明るさ(最大値に対する%。0にはしない)
    "day_percent": 60,            # 元の明るさが分からないときの点灯時の明るさ(%)
    "wake_seconds": 180,          # タッチ一時復帰の長さ
    "port": 8095,
    "allowed_origins": ["http://127.0.0.1:8090", "http://localhost:8090"],
    "interval": 15,               # 常駐時の確認間隔(秒)
}


def _path(env: str, default: str) -> Path:
    return Path(os.environ.get(env) or os.path.expanduser(default))


def config_path() -> Path: return _path("WANI_DISPLAY_CONFIG", "~/.config/wani-display/config.json")
def state_path() -> Path: return _path("WANI_DISPLAY_STATE", "~/.local/state/wani-display/state.json")


def load_config() -> dict:
    cfg = dict(DEFAULTS)
    try:
        cfg.update(json.loads(config_path().read_text(encoding="utf-8")))
    except FileNotFoundError:
        pass
    except ValueError as e:
        print(f"[wani-display] 設定が不正のため既定を使います: {e}", file=sys.stderr)
    if cfg["night_action"] not in ("dim", "off"):
        cfg["night_action"] = "dim"
    cfg["dim_percent"] = min(50, max(1, int(cfg["dim_percent"])))
    return cfg


def load_state() -> dict:
    try:
        s = json.loads(state_path().read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        s = {}
    if s.get("mode") not in MODES:
        s["mode"] = "auto"
    return s


def save_state(s: dict) -> None:
    p = state_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(s, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)


# ---------------------------------------------------------------- 判定(純粋関数)

def _hm(s: str) -> int:
    h, m = s.split(":")
    return int(h) * 60 + int(m)


def in_night(now: datetime, cfg: dict) -> bool:
    """夜間か。start > end なら日をまたぐ(23:00〜06:30)。start == end は夜間なし。"""
    a, b, t = _hm(cfg["night_start"]), _hm(cfg["night_end"]), now.hour * 60 + now.minute
    if a == b:
        return False
    return (a <= t < b) if a < b else (t >= a or t < b)


def desired_state(now: datetime, cfg: dict, state: dict) -> str:
    """on | dim | off。手動モードが優先。一時復帰(wake_until)中は on。"""
    wake = state.get("wake_until")
    if wake and datetime.fromisoformat(wake) > now:
        return "on"
    mode = state.get("mode", "auto")
    if mode in ("on", "dim", "off"):
        return mode
    return cfg["night_action"] if in_night(now, cfg) else "on"


# ---------------------------------------------------------------- バックライト

class Backlight:
    def __init__(self, base: str | None = None, dry_run: bool = False):
        base = base or os.environ.get("WANI_BACKLIGHT_DIR")
        self.dir: Path | None = Path(base) if base else self._detect()
        self.dry = dry_run
        self.log: list[str] = []

    @staticmethod
    def _detect() -> Path | None:
        root = Path("/sys/class/backlight")
        if not root.is_dir():
            return None
        cands = sorted(root.iterdir())
        for pref in ("intel_backlight", "amdgpu_bl", "nvidia_wmi_ec_backlight"):   # firmware/raw 優先順(単純な既定)
            for c in cands:
                if c.name.startswith(pref):
                    return c
        return cands[0] if cands else None

    def _read(self, name: str) -> int:
        return int((self.dir / name).read_text().strip())

    @property
    def available(self) -> bool:
        return bool(self.dir and (self.dir / "brightness").exists() and (self.dir / "max_brightness").exists())

    @property
    def max(self) -> int: return self._read("max_brightness")
    @property
    def brightness(self) -> int: return self._read("brightness")
    @property
    def power(self) -> int:
        try: return self._read("bl_power")
        except (FileNotFoundError, ValueError): return 0

    def can_write(self) -> bool:
        return self.available and os.access(self.dir / "brightness", os.W_OK)

    def _write(self, name: str, value: int) -> None:
        self.log.append(f"{self.dir / name} <- {value}")
        if not self.dry:
            (self.dir / name).write_text(str(value))


def apply_state(bl: Backlight, want: str, cfg: dict, state: dict) -> dict:
    """want に合わせてバックライトを書く。冪等(すでにその状態なら書かない)。点灯→減光/消灯の直前の明るさを state に保存し、点灯時に戻す。"""
    if not bl.available:
        return state
    mx = bl.max
    dim_v = max(1, round(mx * cfg["dim_percent"] / 100))
    cur, powered = bl.brightness, bl.power == 0
    is_on = powered and cur > dim_v
    if want == "on":
        target = state.get("saved_brightness") or round(mx * cfg["day_percent"] / 100)
        target = min(mx, max(dim_v + 1, int(target)))
        if not powered:
            bl._write("bl_power", 0)
        if cur <= dim_v or not powered:
            bl._write("brightness", target)
            state.pop("saved_brightness", None)
    else:
        if is_on:
            state["saved_brightness"] = cur   # 戻すときの明るさ(点灯状態からの遷移でだけ保存)
        if want == "dim":
            if not powered:
                bl._write("bl_power", 0)
            if cur != dim_v:
                bl._write("brightness", dim_v)
        elif want == "off":
            if powered:
                bl._write("bl_power", 4)
    return state


def current_label(bl: Backlight, cfg: dict) -> str | None:
    if not bl.available:
        return None
    dim_v = max(1, round(bl.max * cfg["dim_percent"] / 100))
    if bl.power != 0:
        return "off"
    return "dim" if bl.brightness <= dim_v else "on"


def tick(now: datetime | None = None, dry_run: bool = False, bl: Backlight | None = None) -> dict:
    now = now or datetime.now()
    cfg, state = load_config(), load_state()
    bl = bl or Backlight(dry_run=dry_run)
    want = desired_state(now, cfg, state)
    if state.get("wake_until") and datetime.fromisoformat(state["wake_until"]) <= now:
        state.pop("wake_until")
    state = apply_state(bl, want, cfg, state)
    if not dry_run:
        save_state(state)
    return status(now, cfg, state, bl, want, bl.log)


def status(now, cfg, state, bl, want=None, actions=None) -> dict:
    want = want or desired_state(now, cfg, state)
    return {"state": want, "mode": state.get("mode", "auto"), "night": in_night(now, cfg),
            "wake_until": state.get("wake_until") if state.get("wake_until") and datetime.fromisoformat(state["wake_until"]) > now else None,
            "backlight": str(bl.dir) if bl.dir else None, "available": bl.available, "can_write": bl.can_write(),
            "actual": current_label(bl, cfg), "night_window": f'{cfg["night_start"]}-{cfg["night_end"]}', "night_action": cfg["night_action"],
            "actions": actions or []}


def set_mode(mode: str, **kw) -> dict:
    if mode not in MODES:
        raise ValueError(f"mode は {'/'.join(MODES)} のどれかです")
    s = load_state()
    s["mode"] = mode
    s.pop("wake_until", None)
    save_state(s)
    return tick(**kw)


def wake(now: datetime | None = None, **kw) -> dict:
    now = now or datetime.now()
    cfg, s = load_config(), load_state()
    s["wake_until"] = (now + timedelta(seconds=int(cfg["wake_seconds"]))).isoformat(timespec="seconds")
    save_state(s)
    return tick(now=now, **kw)


def touch(now: datetime | None = None, **kw) -> dict:
    """点灯中のタッチ: 一時復帰中なら期限を延ばす(夜間でない/手動onの昼間は何もしない)。"""
    now = now or datetime.now()
    s = load_state()
    if s.get("wake_until") and datetime.fromisoformat(s["wake_until"]) > now:
        return wake(now, **kw)
    return tick(now=now, **kw)


# ---------------------------------------------------------------- HTTP(127.0.0.1のみ)

def make_handler():
    class H(BaseHTTPRequestHandler):
        server_version = "wani-display"

        def _origin(self) -> str | None:
            o = self.headers.get("Origin")
            return o if o and o in load_config()["allowed_origins"] else None

        def _send(self, code: int, obj: dict) -> None:
            body = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            o = self._origin()
            if o:
                self.send_header("Access-Control-Allow-Origin", o)
                self.send_header("Vary", "Origin")
            self.end_headers()
            self.wfile.write(body)

        def do_OPTIONS(self):
            self.send_response(204)
            o = self._origin()
            if o:
                self.send_header("Access-Control-Allow-Origin", o)
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
                self.send_header("Access-Control-Allow-Private-Network", "true")
            self.end_headers()

        def do_GET(self):
            if self.path == "/status":
                cfg, st = load_config(), load_state()
                self._send(200, status(datetime.now(), cfg, st, Backlight()))
            elif self.path == "/healthz":
                self._send(200, {"ok": True})
            else:
                self._send(404, {"error": "not found"})

        def do_POST(self):
            # 他サイトからの書き込みを防ぐ: Origin があれば許可リストのものだけ(curl等のOriginなしはローカルなので可)
            if self.headers.get("Origin") and not self._origin():
                return self._send(403, {"error": "origin not allowed"})
            n = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                return self._send(400, {"error": "invalid json"})
            try:
                if self.path == "/mode":
                    self._send(200, set_mode(str(body.get("mode", ""))))
                elif self.path == "/wake":
                    self._send(200, wake())
                elif self.path == "/touch":
                    self._send(200, touch())
                else:
                    self._send(404, {"error": "not found"})
            except ValueError as e:
                self._send(400, {"error": str(e)})
            except OSError as e:
                self._send(500, {"error": f"backlight: {e}"})

        def log_message(self, *a):  # 標準のアクセスログは出さない
            pass
    return H


def daemon() -> None:
    cfg = load_config()
    srv = ThreadingHTTPServer(("127.0.0.1", int(cfg["port"])), make_handler())
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print(f"[wani-display] 起動 127.0.0.1:{cfg['port']} 夜間 {cfg['night_start']}-{cfg['night_end']} ({cfg['night_action']})", flush=True)
    last = None
    while True:
        try:
            st = tick()
            if st["state"] != last:
                print(f"[wani-display] {datetime.now():%F %T} -> {st['state']} (mode={st['mode']}) {st['actions']}", flush=True)
                last = st["state"]
            if st["available"] and not st["can_write"] and last is not None:
                print("[wani-display] 警告: バックライトに書き込めません(udevルール未導入?)。README参照", file=sys.stderr, flush=True)
        except Exception as e:  # 1回の失敗で常駐を止めない
            print(f"[wani-display] エラー: {e}", file=sys.stderr, flush=True)
        time.sleep(max(2, int(load_config()["interval"])))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="タッチディスプレイのバックライト制御")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("daemon")
    p = sub.add_parser("status"); p.add_argument("--json", action="store_true")
    p = sub.add_parser("set"); p.add_argument("mode", choices=MODES)
    sub.add_parser("wake")
    p = sub.add_parser("apply"); p.add_argument("--dry-run", action="store_true")
    sub.add_parser("check")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "daemon":
            daemon(); return 0
        if a.cmd == "status":
            st = status(datetime.now(), load_config(), load_state(), Backlight())
        elif a.cmd == "set":
            st = set_mode(a.mode)
        elif a.cmd == "wake":
            st = wake()
        elif a.cmd == "apply":
            st = tick(dry_run=a.dry_run)
            if a.dry_run:
                print("[dry-run] 何も書き込みません。実行するとこうなります:")
        else:   # check
            bl = Backlight()
            print(f"バックライト: {bl.dir or '見つかりません'} / 利用可: {bl.available} / 書き込み可: {bl.can_write()}")
            print(f"設定: {config_path()} ({'あり' if config_path().exists() else '無し=既定'}) / 状態: {state_path()}")
            return 0 if bl.available and bl.can_write() else 1
    except (OSError, ValueError) as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 2
    print(json.dumps(st, ensure_ascii=False, indent=None if getattr(a, "json", False) else 2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
