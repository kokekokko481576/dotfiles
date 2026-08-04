#!/usr/bin/env bash
# aiderをこのデバイスで使えるようにする(guide/24_aider設定.md参照)。
#
# やること: aider-cliイメージのビルド、~/.local/bin/aiderへのシンボリックリンク、
# LITELLM_MASTER_KEYの用意。鍵はこのリポジトリにはコミットしない
# (secretは常にgit管理外)。このデバイスが母艦自身でserver/.envを既に持っている
# 場合はそれをそのまま使い、無ければ母艦(kokko-server-pavilion)へSSHで取りに行き、
# ~/.config/aider-cli/env (このデバイスのローカル、gitの外)に保存する。
# SSHが通らない場合は手動設定の案内を出すだけで、鍵をこの場で対話入力させたりはしない。
set -euo pipefail

DOTFILES_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
AIDER_DIR="$DOTFILES_DIR/server/aider"
SERVER_ENV="$DOTFILES_DIR/server/.env"
KEY_STORE_DIR="$HOME/.config/aider-cli"
KEY_STORE_FILE="$KEY_STORE_DIR/env"
# MagicDNSでのホスト名解決がこの環境では効かないことがあるため、
# 解決できなければtailscale IPに直接フォールバックする。
MOTHERSHIP_HOST="kokko-server-pavilion"
MOTHERSHIP_IP="100.95.62.66"

echo "==> [1/4] aider-cliイメージをビルド"
docker build -t aider-cli "$AIDER_DIR"

echo "==> [2/4] aiderコマンドをリンク"
chmod +x "$AIDER_DIR/aider-wrapper.sh"
mkdir -p "$HOME/.local/bin"
ln -sf "$AIDER_DIR/aider-wrapper.sh" "$HOME/.local/bin/aider"

echo "==> [3/4] LITELLM_MASTER_KEYの用意"
if [ -n "${LITELLM_MASTER_KEY:-}" ]; then
  echo "    環境変数に既にあるので何もしません。"
elif [ -f "$SERVER_ENV" ] && grep -q '^LITELLM_MASTER_KEY=' "$SERVER_ENV"; then
  echo "    このデバイスの server/.env にあるのでそれを使います(母艦自身)。"
elif [ -f "$KEY_STORE_FILE" ]; then
  echo "    既に $KEY_STORE_FILE に保存済みです。"
else
  MOTHERSHIP=""
  for candidate in "$MOTHERSHIP_HOST" "$MOTHERSHIP_IP"; do
    if command -v ssh >/dev/null 2>&1 \
        && ssh -o BatchMode=yes -o ConnectTimeout=5 "$candidate" true 2>/dev/null; then
      MOTHERSHIP="$candidate"
      break
    fi
  done
  if [ -n "$MOTHERSHIP" ]; then
    echo "    母艦($MOTHERSHIP)へSSHして取得します..."
    KEY="$(ssh -o BatchMode=yes "$MOTHERSHIP" \
      "grep -m1 '^LITELLM_MASTER_KEY=' ~/dotfiles/server/.env | cut -d= -f2-")"
    if [ -z "$KEY" ]; then
      echo "    取得できませんでした。母艦側のserver/.envを確認してください。" >&2
      exit 1
    fi
    mkdir -p "$KEY_STORE_DIR"
    printf 'LITELLM_MASTER_KEY=%s\n' "$KEY" > "$KEY_STORE_FILE"
    chmod 700 "$KEY_STORE_DIR"
    chmod 600 "$KEY_STORE_FILE"
    echo "    $KEY_STORE_FILE に保存しました(git管理外・このデバイスのみ)。"
  else
    echo "    母艦へSSHできませんでした。手動で以下のいずれかをしてください:" >&2
    echo "      1) SSH鍵認証を設定してこのスクリプトを再実行する" >&2
    echo "      2) 手動で $KEY_STORE_FILE に LITELLM_MASTER_KEY=... を書く" >&2
    echo "      3) シェルの設定ファイルで export LITELLM_MASTER_KEY=... する" >&2
  fi
fi

echo "==> [4/4] PATHの確認"
case ":$PATH:" in
  *":$HOME/.local/bin:"*)
    echo "    ~/.local/bin は既にPATHに入っています。"
    ;;
  *)
    echo "    ~/.local/bin がPATHに無いようです。シェルの設定ファイル" >&2
    echo "    (~/.bashrc や ~/.zshrc)に以下を追加してください:" >&2
    echo '      export PATH="$HOME/.local/bin:$PATH"' >&2
    ;;
esac

echo
echo "セットアップ完了。試しに:"
echo "  cd ~/dotfiles && aider --message \"READMEに一言コメントを追加して\""
