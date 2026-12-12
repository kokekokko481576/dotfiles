#!/usr/bin/env bash
# install.sh — wani-display と wani-kiosk を systemd user に導入する(冪等)。
#   bash install.sh --dry-run          何をするかだけ表示(何も変更しない)
#   bash install.sh                    ユニットと設定を配置し、wani-display を有効化(キオスクは有効化しない)
#   bash install.sh --enable-kiosk     さらに wani-kiosk を有効化(次回ログインから全画面で自動表示。今は起動しない)
#   bash install.sh --start            有効化したユニットをいま起動する(画面が切り替わります)
# sudoが必要な手順(udevルール・videoグループ)は自動では行わず、最後に表示します。
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
UNIT_DIR="$HOME/.config/systemd/user"
CFG_DIR="$HOME/.config/wani-display"
DRY=0; KIOSK=0; START=0
for a in "$@"; do case "$a" in
  --dry-run) DRY=1 ;; --enable-kiosk) KIOSK=1 ;; --start) START=1 ;;
  -h|--help) sed -n 2,8p "$0"; exit 0 ;;
  *) echo "不明な引数: $a" >&2; exit 2 ;; esac; done

run() { if ((DRY)); then echo "[dry-run] $*"; else echo "+ $*"; "$@"; fi; }
[[ "$(id -u)" -ne 0 ]] || { echo "rootでは実行しないでください(systemd userに入れます)" >&2; exit 1; }

# 配置先がdotfilesの標準位置(~/dotfiles)でなければ、ユニットの %h/dotfiles を実パスに置換して入れる
render() { sed "s#%h/dotfiles/server/display#$DIR#g" "$1"; }
place() {  # place <src> <dest>: 内容が同じなら何もしない
  local out; out="$(render "$1")"
  if [[ -f "$2" ]] && [[ "$(cat "$2")" == "$out" ]]; then echo "= 変更なし: $2"; return; fi
  if ((DRY)); then echo "[dry-run] 配置: $2"; else mkdir -p "$(dirname "$2")"; printf '%s\n' "$out" > "$2"; echo "+ 配置: $2"; fi
}

place "$DIR/systemd/wani-display.service" "$UNIT_DIR/wani-display.service"
place "$DIR/systemd/wani-kiosk.service" "$UNIT_DIR/wani-kiosk.service"
if [[ ! -f "$CFG_DIR/config.json" ]]; then
  if ((DRY)); then echo "[dry-run] 設定の雛形: $CFG_DIR/config.json"; else mkdir -p "$CFG_DIR"; cp "$DIR/config.example.json" "$CFG_DIR/config.json"; echo "+ 設定の雛形: $CFG_DIR/config.json"; fi
else echo "= 変更なし: $CFG_DIR/config.json"; fi

run systemctl --user daemon-reload
run systemctl --user enable wani-display.service
((KIOSK)) && run systemctl --user enable wani-kiosk.service
if ((START)); then
  run systemctl --user restart wani-display.service
  ((KIOSK)) && run systemctl --user restart wani-kiosk.service
fi

echo
echo "--- 本人の作業(sudoが必要なため自動では行いません) ---"
if [[ -w /sys/class/backlight/intel_backlight/brightness ]] 2>/dev/null; then echo "バックライトは書き込み可能です。"; else
cat <<MSG
1. バックライトを一般ユーザーで書けるようにする:
     sudo cp $DIR/90-wani-backlight.rules /etc/udev/rules.d/
     sudo udevadm control --reload && sudo udevadm trigger --subsystem-match=backlight
     sudo usermod -aG video "\$USER"      # その後ログインし直す
2. 確認(書き込みはしません): python3 $DIR/wani_display.py check
MSG
fi
echo "3. 自動起動に使う: GNOMEの自動ログイン(設定済み)で、ログイン後にキオスクが起動します(--enable-kiosk)。"
