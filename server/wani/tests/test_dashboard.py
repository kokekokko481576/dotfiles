"""タッチディスプレイ用ダッシュボード(dashboard.html)の配線テスト(ADR 0019)。"""
from pathlib import Path

ST = Path(__file__).resolve().parent.parent / "static"
rd = lambda n: (ST / n).read_text(encoding="utf-8")


def test_dashboard_files_and_tiles():
    html = rd("dashboard.html")
    for t in ("t-tasks", "t-money", "t-sleep", "t-activity"):
        assert f'id="{t}"' in html
    assert "dashboard.css" in html and "dashboard.js" in html and 'href="pc.html' in html
    for b in ("auto", "on", "dim", "off"):
        assert f'data-mode="{b}"' in html
    assert 'id="d-night"' in html                                  # 夜間(減光・消灯中)の暗い画面+タッチで復帰


def test_dashboard_reads_existing_apis_and_is_readonly():
    js = rd("dashboard.js")
    for p in ("api/state", "api/money/conservative", "api/money/forecast", "api/sleep/summary", "api/activity/summary"):
        assert p in js
    assert "innerHTML" not in js and "PUT" not in js and "DELETE" not in js and "localStorage" not in js and "sessionStorage" not in js
    assert "http://127.0.0.1:8095" in js                            # 表示制御はホスト側のloopbackだけ
    assert "/wake" in js and "/mode" in js


def test_dashboard_css_white_base_touch_targets():
    css = rd("dashboard.css")
    assert "color-scheme: light" in css and "prefers-color-scheme" not in css and "--bg:#f6f7f9" in css
    assert "min-height: 56px" in css                                # タッチしやすい大きさ
    assert ".d-night" in css


def test_dashboard_served_as_static():
    from fastapi import FastAPI
    from fastapi.staticfiles import StaticFiles
    from fastapi.testclient import TestClient
    app = FastAPI()
    app.mount("/", StaticFiles(directory=str(ST), html=True))
    c = TestClient(app)
    for n in ("dashboard.html", "dashboard.js", "dashboard.css"):
        assert c.get("/" + n).status_code == 200, n
