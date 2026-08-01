#!/usr/bin/env bash
# =============================================================
# setup_gpu_node.sh — GPU推論ノード(dual bootラップトップ)セットアップ
#
# このマシン自体はdocker-composeスタックを動かさない。Ollama(GPU推論)だけを
# 立てて、母艦(kokko-server-pavilion)のlitellmから呼び出せる「計算担当」に
# するためのスクリプト。詳細・運用ルールは guide/22_GPU推論ノード設定.md 参照。
#
# 使い方: cd ~/dotfiles/server && bash scripts/setup_gpu_node.sh
# 前提: dotfilesをclone済み、Ubuntu側で通常のinstall.shは実行済み(zsh等)
# =============================================================
set -euo pipefail

COLOR_BLUE="\033[34m"; COLOR_GREEN="\033[32m"; COLOR_YELLOW="\033[33m"; COLOR_RED="\033[31m"; COLOR_RESET="\033[0m"
log_info() { echo -e "${COLOR_BLUE}[INFO]${COLOR_RESET} $1"; }
log_ok()   { echo -e "${COLOR_GREEN}[OK]${COLOR_RESET} $1"; }
log_warn() { echo -e "${COLOR_YELLOW}[WARN]${COLOR_RESET} $1"; }
log_err()  { echo -e "${COLOR_RED}[ERROR]${COLOR_RESET} $1"; }

# 実機は4GB VRAM(RTX3050Ti)。qwen2.5:7b(Q4)は既にCPU/GPU分散で動作中(ollama ps参照)。
# 変えたい場合は引数で渡す:
#   bash scripts/setup_gpu_node.sh qwen2.5:14b
OLLAMA_MODEL="${1:-qwen2.5:7b}"

echo "=== GPU推論ノード セットアップ ==="
echo "対象モデル: $OLLAMA_MODEL (変更したい場合は引数で指定: bash $0 <model>)"
echo

# ---- GPU確認 ----
if command -v nvidia-smi >/dev/null 2>&1; then
  log_ok "NVIDIA GPU検出:"
  nvidia-smi --query-gpu=name,memory.total,power.limit --format=csv,noheader
else
  log_warn "nvidia-smiが見つかりません。NVIDIAドライバ未導入の可能性があります。"
  log_warn "Ubuntuの「ソフトウェアとアップデート」→「追加のドライバー」から導入してから再実行してください。"
  log_warn "(このまま続行するとOllamaはCPU推論にフォールバックします)"
fi
echo

# ---- Tailscale確認 ----
if ! command -v tailscale >/dev/null 2>&1; then
  log_info "Tailscaleをインストールします..."
  curl -fsSL https://tailscale.com/install.sh | sh
fi

if ! tailscale status >/dev/null 2>&1; then
  log_warn "Tailscaleが未接続です。ログインしてください:"
  echo "    sudo tailscale up"
  log_warn "ログイン後、このスクリプトを再実行してください。"
  exit 1
fi
TS_HOSTNAME=$(tailscale status --self --json 2>/dev/null | grep -o '"DNSName":"[^"]*"' | head -1 | cut -d'"' -f4 | sed 's/\.$//')
log_ok "Tailscale接続済み: ${TS_HOSTNAME:-(ホスト名取得失敗、tailscale statusで確認してください)}"
echo

# ---- Ollamaインストール ----
if ! command -v ollama >/dev/null 2>&1; then
  log_info "Ollamaをインストールします(公式スクリプト、NVIDIA GPUを自動検出)..."
  curl -fsSL https://ollama.com/install.sh | sh
else
  log_ok "Ollamaは導入済みです。"
fi
echo

# ---- OLLAMA_HOSTをtailnet向けに開放 ----
# 既定では127.0.0.1のみ待受のため、他ホスト(母艦)から届くように0.0.0.0へ変更する。
# 到達範囲の制限はここではなくufw側(下)で行う。
log_info "systemd drop-inでOllamaを0.0.0.0:11434で待受するよう設定..."
sudo mkdir -p /etc/systemd/system/ollama.service.d
sudo tee /etc/systemd/system/ollama.service.d/override.conf >/dev/null <<'EOF'
[Service]
Environment="OLLAMA_HOST=0.0.0.0:11434"
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now ollama
sudo systemctl restart ollama
log_ok "Ollamaサービスを再起動しました。"
echo

# ---- ufw: tailnet以外からの11434到達を遮断 ----
# 母艦(plan/08_security.md)と同じ「default deny incoming + tailscale0は全許可」パターン。
# このマシンは日常使いのデスクトップも兼ねるため、有効化は確認を挟む。
echo -ne "${COLOR_YELLOW}ufwで「Tailscale以外からの着信を拒否」に設定しますか？(母艦と同じ方針。既存のufw設定がある場合は上書きされません) [Y/n]${COLOR_RESET} "
read -r ans
ans="${ans:-y}"
if [[ "$ans" =~ ^[Yy] ]]; then
  if ! command -v ufw >/dev/null 2>&1; then
    sudo apt update && sudo apt install -y ufw
  fi
  sudo ufw allow in on tailscale0
  sudo ufw default deny incoming
  sudo ufw --force enable
  log_ok "ufw設定完了。tailscale0以外からの着信はデフォルト拒否です。"
  log_warn "SSHなどでLANから直接繋ぎたい場合は、母艦のguide/08と同様に個別allowを追加してください。"
else
  log_warn "ufw設定をスキップしました。他ホストから11434に到達できてしまう点に注意してください。"
fi
echo

# ---- モデルpull ----
log_info "モデル ($OLLAMA_MODEL) をpullします..."
ollama pull "$OLLAMA_MODEL"
log_ok "モデルpull完了。"
echo

echo "=== セットアップ完了 ==="
echo "このマシンのTailscaleホスト名: ${TS_HOSTNAME:-tailscale status --self で確認}"
echo
echo "次のステップ(母艦=kokko-server-pavilion側):"
echo "  1. server/.env に以下を追記:"
echo "       GPU_NODE_OLLAMA_URL=http://${TS_HOSTNAME:-<このマシンのtailscale名>}:11434"
echo "  2. server/litellm/config.yaml の ollama-thirdwave-* モデル名が、pullしたモデル ($OLLAMA_MODEL) と一致しているか確認"
echo "     (異なる場合はconfig.yamlの model: ollama/... を書き換える)"
echo "  3. 母艦側で: docker compose up -d litellm"
echo "  4. 疎通確認: curl http://${TS_HOSTNAME:-<tailscale名>}:11434/api/tags"
echo
echo "詳細・運用ルール(電源の入れっぱなし方針など)は guide/22_GPU推論ノード設定.md 参照。"
