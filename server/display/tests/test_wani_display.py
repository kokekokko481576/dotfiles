"""wani-display のテスト。実機のバックライトには触れない(偽のsysfsディレクトリ+一時HOMEだけを使う)。"""
import json
import subprocess
import sys
import threading
import urllib.request
from datetime import datetime, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

D = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(D))
import wani_display as wd  # noqa: E402


@pytest.fixture
def env(tmp_path, monkeypatch):
    bl = tmp_path / "backlight"
    bl.mkdir()
    for n, v in (("max_brightness", 1000), ("brightness", 600), ("bl_power", 0)):
        (bl / n).write_text(str(v))
    monkeypatch.setenv("WANI_BACKLIGHT_DIR", str(bl))
    monkeypatch.setenv("WANI_DISPLAY_STATE", str(tmp_path / "state.json"))
    monkeypatch.setenv("WANI_DISPLAY_CONFIG", str(tmp_path / "config.json"))
    return bl


def rd(bl, n): return int((bl / n).read_text())
def at(h, m=0, day=12): return datetime(2026, 12, day, h, m)


def test_night_window_wraps_midnight_and_edges():
    cfg = dict(wd.DEFAULTS)
    assert wd.in_night(at(23, 0), cfg) and wd.in_night(at(2), cfg) and wd.in_night(at(6, 29), cfg)
    assert not wd.in_night(at(6, 30), cfg) and not wd.in_night(at(12), cfg) and not wd.in_night(at(22, 59), cfg)
    assert not wd.in_night(at(3), {**cfg, "night_start": "03:00", "night_end": "03:00"})     # 開始==終了は夜間なし
    assert wd.in_night(at(13), {**cfg, "night_start": "12:00", "night_end": "14:00"})          # 日をまたがない設定


def test_desired_state_priority_manual_wake_and_auto():
    cfg = dict(wd.DEFAULTS)
    assert wd.desired_state(at(12), cfg, {"mode": "auto"}) == "on"
    assert wd.desired_state(at(1), cfg, {"mode": "auto"}) == "dim"
    assert wd.desired_state(at(1), {**cfg, "night_action": "off"}, {"mode": "auto"}) == "off"
    assert wd.desired_state(at(12), cfg, {"mode": "off"}) == "off"          # 手動は昼でも優先
    assert wd.desired_state(at(1), cfg, {"mode": "on"}) == "on"
    future = (at(1) + timedelta(seconds=60)).isoformat()
    assert wd.desired_state(at(1), cfg, {"mode": "auto", "wake_until": future}) == "on"      # 一時復帰
    assert wd.desired_state(at(1), cfg, {"mode": "off", "wake_until": future}) == "on"
    past = (at(1) - timedelta(seconds=1)).isoformat()
    assert wd.desired_state(at(1), cfg, {"mode": "auto", "wake_until": past}) == "dim"       # 期限切れは戻る


def test_night_dims_and_morning_restores_original_brightness(env):
    s = wd.tick(now=at(23, 30))
    assert s["state"] == "dim" and rd(env, "brightness") == 30 and rd(env, "bl_power") == 0     # 3% of 1000
    assert wd.load_state()["saved_brightness"] == 600
    wd.tick(now=at(23, 45))                                                                     # 冪等: 再適用でも保存値は壊れない
    assert wd.load_state()["saved_brightness"] == 600 and rd(env, "brightness") == 30
    s = wd.tick(now=at(6, 30))
    assert s["state"] == "on" and rd(env, "brightness") == 600 and "saved_brightness" not in wd.load_state()


def test_off_uses_bl_power_and_restores(env):
    wd.set_mode("off")
    assert rd(env, "bl_power") == 4 and rd(env, "brightness") == 600                              # 明るさ自体は触らない
    wd.set_mode("on")
    assert rd(env, "bl_power") == 0 and rd(env, "brightness") == 600


def test_wake_temporarily_then_returns_and_touch_extends(env):
    wd.set_mode("dim")
    assert rd(env, "brightness") == 30
    s = wd.wake(now=at(1))
    assert s["state"] == "on" and rd(env, "brightness") == 600 and s["wake_until"]
    assert wd.tick(now=at(1, 2))["state"] == "on"                                                 # 180秒以内は点灯のまま
    s = wd.touch(now=at(1, 2))                                                                    # 触ると延長
    assert datetime.fromisoformat(s["wake_until"]) > at(1, 4)
    assert wd.tick(now=at(1, 10))["state"] == "dim" and rd(env, "brightness") == 30                # 期限後は元の手動減光へ
    assert wd.load_state()["saved_brightness"] == 600


def test_dry_run_writes_nothing(env, tmp_path):
    before = {n: rd(env, n) for n in ("brightness", "bl_power")}
    s = wd.tick(now=at(2), dry_run=True)
    assert s["state"] == "dim" and any("brightness" in a for a in s["actions"])
    assert {n: rd(env, n) for n in before} == before and not (tmp_path / "state.json").exists()


def test_missing_or_unwritable_backlight_is_safe(tmp_path, monkeypatch):
    monkeypatch.setenv("WANI_BACKLIGHT_DIR", str(tmp_path / "none"))
    monkeypatch.setenv("WANI_DISPLAY_STATE", str(tmp_path / "s.json"))
    monkeypatch.setenv("WANI_DISPLAY_CONFIG", str(tmp_path / "c.json"))
    s = wd.tick(now=at(2))
    assert s["available"] is False and s["actual"] is None
    assert wd.main(["check"]) == 1
    with pytest.raises(ValueError):
        wd.set_mode("bogus")


def test_config_overrides_and_bad_values(env, tmp_path):
    (tmp_path / "config.json").write_text(json.dumps({"night_start": "22:00", "night_action": "off", "dim_percent": 999}))
    cfg = wd.load_config()
    assert cfg["night_start"] == "22:00" and cfg["night_action"] == "off" and cfg["dim_percent"] == 50
    (tmp_path / "config.json").write_text("{broken")
    assert wd.load_config()["night_start"] == "23:00"                                                # 壊れた設定は既定に


def serve():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), wd.make_handler())
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def call(url, method="GET", body=None, origin=None):
    req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={**({"Origin": origin} if origin else {}), "Content-Type": "application/json"})
    try:
        r = urllib.request.urlopen(req)
        return r.status, json.loads(r.read() or b"{}"), r.headers
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}"), e.headers


def test_http_status_mode_wake_cors_and_origin_guard(env):
    srv, u = serve()
    try:
        c, j, h = call(u + "/status", origin="http://127.0.0.1:8090")
        assert c == 200 and j["state"] in ("on", "dim") and h["Access-Control-Allow-Origin"] == "http://127.0.0.1:8090"
        assert call(u + "/status", origin="http://evil.example")[2].get("Access-Control-Allow-Origin") is None
        assert call(u + "/mode", "POST", {"mode": "dim"}, origin="http://127.0.0.1:8090")[1]["state"] == "dim"
        assert rd(env, "brightness") == 30
        assert call(u + "/mode", "POST", {"mode": "nope"})[0] == 400
        assert call(u + "/mode", "POST", {"mode": "off"}, origin="http://evil.example")[0] == 403     # 他サイトからは操作不可
        assert rd(env, "bl_power") == 0
        c, j, _ = call(u + "/wake", "POST", {})
        assert c == 200 and j["state"] == "on" and rd(env, "brightness") == 600
        assert call(u + "/nothing")[0] == 404
        assert call(u + "/status", "OPTIONS", origin="http://127.0.0.1:8090")[0] == 204
    finally:
        srv.shutdown()


def test_bind_is_loopback_only():
    src = (D / "wani_display.py").read_text(encoding="utf-8")
    assert '("127.0.0.1", int(cfg["port"]))' in src and "0.0.0.0" not in src


def sh(args, **kw):
    return subprocess.run(args, capture_output=True, text=True, **kw)


def test_shell_scripts_syntax_and_install_dry_run_changes_nothing(tmp_path):
    for f in ("kiosk.sh", "install.sh", "uninstall.sh"):
        assert sh(["bash", "-n", str(D / f)]).returncode == 0, f
    home = tmp_path / "home"
    home.mkdir()
    r = sh(["bash", str(D / "install.sh"), "--dry-run", "--enable-kiosk"], env={"HOME": str(home), "PATH": "/usr/bin:/bin"})
    assert r.returncode == 0 and "[dry-run]" in r.stdout and "wani-kiosk.service" in r.stdout
    assert list(home.rglob("*")) == []                                                                # 何も作られない
    k = sh(["bash", str(D / "kiosk.sh"), "--dry-run"], env={"HOME": str(home), "PATH": "/usr/bin:/bin"})
    assert k.returncode == 0 and "--kiosk" in k.stdout and "dashboard.html" in k.stdout and list(home.rglob("*")) == []


def test_systemd_units_restart_and_autostart():
    d = (D / "systemd" / "wani-display.service").read_text()
    k = (D / "systemd" / "wani-kiosk.service").read_text()
    assert "Restart=always" in d and "Restart=always" in k and "StartLimitIntervalSec=0" in k
    assert "WantedBy=graphical-session.target" in k and "WantedBy=default.target" in d
    assert "docker" not in d.lower() and "docker" not in k.lower()                                    # サーバー処理には触れない
