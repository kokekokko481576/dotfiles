#!/usr/bin/env bash
# kiosk.sh — タッチディスプレイにwaniダッシュボードを全画面表示する(Firefox kiosk)。
# systemd user の wani-kiosk.service から起動する。落ちたら systemd が再起動する。
# 手動確認(画面を占有します): bash kiosk.sh      確認だけ(起動しない): bash kiosk.sh --dry-run
set -euo pipefail

URL="${WANI_KIOSK_URL:-http://127.0.0.1:8090/dashboard.html}"
HEALTH="${WANI_KIOSK_HEALTH:-http://127.0.0.1:8090/healthz}"
# Ubuntuの firefox は snap。snapは隠しディレクトリを使えないので ~/snap/firefox/common 配下にプロファイルを置く
PROFILE="${WANI_KIOSK_PROFILE:-$HOME/snap/firefox/common/wani-kiosk-profile}"
FF="${WANI_KIOSK_BROWSER:-firefox}"

if [[ "${1:-}" == "--dry-run" ]]; then
  echo "[dry-run] ブラウザ: $(command -v "$FF" || echo '見つかりません')"
  echo "[dry-run] URL: $URL (ヘルス: $HEALTH)"
  echo "[dry-run] プロファイル: $PROFILE"
  echo "[dry-run] 実行コマンド: MOZ_ENABLE_WAYLAND=1 $FF --kiosk --no-remote --profile $PROFILE $URL"
  exit 0
fi

command -v "$FF" >/dev/null || { echo "[kiosk] $FF が見つかりません" >&2; exit 1; }

# waniが起動するまで待つ(起動直後・再ビルド中でも空白ページを出さない)
until curl -fsS -m 3 "$HEALTH" >/dev/null 2>&1; do sleep 3; done

mkdir -p "$PROFILE"
# 落ちた後の再起動で「セッションを復元しますか」等が出ないようにする
cat > "$PROFILE/user.js" <<'JS'
user_pref("browser.sessionstore.resume_from_crash", false);
user_pref("browser.sessionstore.max_resumed_crashes", 0);
user_pref("browser.shell.checkDefaultBrowser", false);
user_pref("browser.startup.homepage_override.mstone", "ignore");
user_pref("browser.tabs.warnOnClose", false);
user_pref("toolkit.startup.max_resumed_crashes", -1);
user_pref("datareporting.policy.dataSubmissionEnabled", false);
user_pref("app.update.auto", false);
user_pref("dom.disable_open_during_load", true);
user_pref("browser.cache.disk.enable", false);
JS
rm -f "$PROFILE"/lock "$PROFILE"/.parentlock 2>/dev/null || true   # 異常終了後の残骸

export MOZ_ENABLE_WAYLAND=1
exec "$FF" --kiosk --no-remote --profile "$PROFILE" "$URL"
