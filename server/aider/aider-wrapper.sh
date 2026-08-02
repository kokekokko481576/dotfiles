#!/usr/bin/env bash
# aider-chatをdockerコンテナ(aider-cli image)で実行するラッパー。
# 母艦のシステムPython(3.14)がaider-chatの依存パッケージ(numpy等)のwheel
# ビルドに失敗するため、Python 3.12のコンテナに隔離している
# (詳細: ~/dotfiles/server/guide/24_aider設定.md)。
# litellm経由でGPU推論ノードのqwen2.5-coder:14bを既定モデルにする。
set -euo pipefail

ENV_FILE="$HOME/dotfiles/server/.env"
LITELLM_MASTER_KEY="$(grep -m1 '^LITELLM_MASTER_KEY=' "$ENV_FILE" | cut -d= -f2-)"

# SSH越しの対話利用ではTTYが要るが、スクリプト/CI経由の非対話実行だと
# `-t`があるとdockerがエラーになるため、stdinがTTYかどうかで切り替える。
if [ -t 0 ]; then
  TTY_FLAGS="-it"
else
  TTY_FLAGS="-i"
fi

exec docker run $TTY_FLAGS --rm \
  --network server_default \
  -v "$PWD:/workspace" \
  -w /workspace \
  -v "$HOME/dotfiles/git/.gitconfig:/root/.gitconfig-host:ro" \
  -e OPENAI_API_BASE="http://litellm:4000/v1" \
  -e OPENAI_API_KEY="$LITELLM_MASTER_KEY" \
  aider-cli \
  --model "openai/${AIDER_MODEL:-ollama-thirdwave-qwen2.5-coder:14b}" \
  "$@"
