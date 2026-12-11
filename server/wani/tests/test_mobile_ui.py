"""スマホUI(ボトムタブ)の静的構造テスト。既存のPWA/TWA資産(ぼうけん/リスト/マップ)を壊していないこと、
PWAのキャッシュ対象と読み込みが整合していること、認証情報の入力欄やinnerHTMLを持たないことを確認する。"""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parent.parent / "static"
read = lambda n: (STATIC / n).read_text(encoding="utf-8")


def test_legacy_task_app_is_intact():
    h = read("index.html")
    # 既存の3モードとその器(app.js/classic.js/adventure.js/map.js が参照するID)
    for needle in ['data-mode="adventure"', 'data-mode="classic"', 'data-mode="map"', 'id="view-classic"',
                   'id="view-adventure"', 'id="view-map"', 'id="adv-canvas"', 'id="sheet-backdrop"',
                   'id="plan-backdrop"', 'id="add-backdrop"', 'src="app.js', 'rel="manifest"', "viewport-fit=cover"]:
        assert needle in h, needle
    # 既存アプリ本体は #tasks-app として残る(スマホ用ページはその外側)
    assert 'id="tasks-app"' in h and h.index('id="tasks-app"') < h.index('id="m-app"')


def test_bottom_nav_has_all_destinations():
    h = read("index.html")
    nav = re.search(r'<nav class="m-nav".*?</nav>', h, re.S).group(0)
    assert re.findall(r'data-tab="(\w+)"', nav) == ["home", "tasks", "money", "health", "conn"]
    for page in ("m-home", "m-money", "m-health", "m-conn"):
        assert f'id="{page}"' in h
    assert "mobile.js" in h and "mobile.css" in h


def test_service_worker_caches_every_asset_that_exists():
    sw = read("sw.js")
    assets = re.findall(r'"([\w./-]+\.(?:js|css|html|json|png))"', sw.split("const ASSETS")[1].split("];")[0])
    assert "mobile.js" in assets and "mobile.css" in assets
    for a in assets:
        assert (STATIC / a).exists(), a  # cache.addAll は1つでも404だとインストールに失敗する
    ver = re.search(r'const CACHE = "wani-v(\d+)"', sw)
    assert ver and int(ver.group(1)) >= 13  # 静的資産を変えたのでキャッシュ版を上げている


def test_manifest_unchanged_for_twa():
    m = read("manifest.json")
    assert '"display": "standalone"' in m and '"start_url": "./"' in m and '"scope": "./"' in m


def test_mobile_js_syntax():
    node = shutil.which("node")
    if not node:
        pytest.skip("node がない")
    r = subprocess.run([node, "--check", str(STATIC / "mobile.js")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_mobile_js_security_and_money_rules():
    js = "\n".join(l for l in read("mobile.js").splitlines() if not l.strip().startswith("//"))  # コメント行は除く
    assert "innerHTML" not in js and "outerHTML" not in js and "insertAdjacentHTML" not in js
    assert 'type="password"' not in js and "type: \"password\"" not in js
    assert all("wani.cand.sort" in l for l in js.splitlines() if "localStorage" in l)  # 金銭・健康データや認証情報をブラウザに保存しない (例外: 定期候補の並び順の設定のみ。#15)
    # 定期イベントは固定額のみ(ADR 0007)。スマホからも cost_class は固定で送る
    assert 'cost_class: "fixed"' in js
    # 書き込みは操作者を記録する(監査ログ)
    assert '"X-Wani-Actor": "mobile-ui"' in js
    # OAuthログインは未実装のままボタンを無効にし、理由を表示する
    assert "login_available" in js and "いまは押せません" in js


def test_mobile_css_touch_and_safe_area():
    css = read("mobile.css")
    assert "env(safe-area-inset-bottom)" in css and "env(safe-area-inset-top)" in css
    assert "overflow-x: hidden" in css
    assert re.search(r"\.m-btn \{[^}]*min-height: 44px", css)
    assert re.search(r"\.m-nav button \{[^}]*min-height: var\(--m-nav-h\)", css)
    assert "touch-action: pan-y" in css  # グラフのドラッグ中も縦スクロールは通す
