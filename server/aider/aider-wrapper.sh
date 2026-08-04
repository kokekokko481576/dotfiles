#!/usr/bin/env bash
# aider-chatをdockerコンテナ(aider-cli image)で実行するラッパー。
# 母艦のシステムPython(3.14)がaider-chatの依存パッケージ(numpy等)のwheel
# ビルドに失敗するため、Python 3.12のコンテナに隔離している
# (詳細: ~/dotfiles/server/guide/24_aider設定.md)。
# litellm経由でGPU推論ノードのqwen2.5-coder:14bを既定モデルにする。
#
# litellmはtailscale IP(100.95.62.66:4000)に直接bindして公開されているため、
# このスクリプトは母艦上でもtailscale内の他デバイス上でも同じ設定で動く
# (docker networkへの参加は不要)。他デバイスで使う場合はdockerとaider-cli
# イメージ(server/aider/Dockerfile)がそのデバイス上にも必要。
set -euo pipefail

LITELLM_URL="${LITELLM_URL:-http://100.95.62.66:4000/v1}"

# LITELLM_MASTER_KEYが環境変数で既に渡されていればそれを使う。無ければ
# 母艦の.env(このデバイスがそれ自体なら)、それも無ければsetup.shが
# SSH経由で取得して保存した ~/.config/aider-cli/env を順に見る。
if [ -z "${LITELLM_MASTER_KEY:-}" ]; then
  ENV_FILE="$HOME/dotfiles/server/.env"
  if [ -f "$ENV_FILE" ]; then
    LITELLM_MASTER_KEY="$(grep -m1 '^LITELLM_MASTER_KEY=' "$ENV_FILE" | cut -d= -f2-)"
  fi
fi
if [ -z "${LITELLM_MASTER_KEY:-}" ] && [ -f "$HOME/.config/aider-cli/env" ]; then
  # shellcheck disable=SC1091
  source "$HOME/.config/aider-cli/env"
fi
if [ -z "${LITELLM_MASTER_KEY:-}" ]; then
  echo "LITELLM_MASTER_KEYが見つかりません。server/aider/setup.shを実行するか、" >&2
  echo "環境変数で渡してください: export LITELLM_MASTER_KEY=..." >&2
  exit 1
fi

# SSH越しの対話利用ではTTYが要るが、スクリプト/CI経由の非対話実行だと
# `-t`があるとdockerがエラーになるため、stdinがTTYかどうかで切り替える。
if [ -t 0 ]; then
  TTY_FLAGS="-it"
else
  TTY_FLAGS="-i"
fi

GITCONFIG_MOUNT=()
if [ -f "$HOME/dotfiles/git/.gitconfig" ]; then
  GITCONFIG_MOUNT=(-v "$HOME/dotfiles/git/.gitconfig:/root/.gitconfig-host:ro")
elif [ -f "$HOME/.gitconfig" ]; then
  GITCONFIG_MOUNT=(-v "$HOME/.gitconfig:/root/.gitconfig-host:ro")
fi

exec docker run $TTY_FLAGS --rm \
  -v "$PWD:/workspace" \
  -w /workspace \
  "${GITCONFIG_MOUNT[@]}" \
  -e OPENAI_API_BASE="$LITELLM_URL" \
  -e OPENAI_API_KEY="$LITELLM_MASTER_KEY" \
  aider-cli \
  --model "openai/${AIDER_MODEL:-Qwen2.5-Coder:14B-ollama-thirdwave}" \
  "$@"
