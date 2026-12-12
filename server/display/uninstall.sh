#!/usr/bin/env bash
# uninstall.sh — wani-display / wani-kiosk を止めて無効化する(設定・状態ファイルは残す)。--dry-run あり。
set -euo pipefail
DRY=0; [[ "${1:-}" == "--dry-run" ]] && DRY=1
run() { if ((DRY)); then echo "[dry-run] $*"; else echo "+ $*"; "$@" || true; fi; }
for u in wani-kiosk wani-display; do run systemctl --user disable --now "$u.service"; done
echo "バックライトを元に戻す: python3 $(cd "$(dirname "$0")" && pwd)/wani_display.py set on"
