#!/bin/bash
# setup_pc.sh — 通常のUbuntu PC用セットアップ(サーバー設定は一切含まない)。
#   bash scripts/setup_pc.sh --dry-run        何をするかだけ表示(何も変更しない)
#   bash scripts/setup_pc.sh                  対話しながら入れる
#   bash scripts/setup_pc.sh --yes            すべて確認なしで入れる
#   bash scripts/setup_pc.sh --only zsh,git   指定した部品だけ
# 部品: zsh neovim vscode tmux mozc git typst (既存の scripts/setup_*.sh を呼ぶ。何度実行しても同じ結果になる)
# サーバー(Docker/Tailscale/wani等)を復旧したいときは scripts/setup_server_recover.sh を使う。
set -eu

DOTFILES_DIR=$(cd "$(dirname "$0")/.."; pwd)
source "$DOTFILES_DIR/lib/utils.sh"
source "$DOTFILES_DIR/lib/setup_common.sh"

ALL=(zsh neovim vscode tmux mozc git typst)
ONLY=""
for a in "$@"; do case "$a" in
  --dry-run) DRY=1 ;; --yes|-y) YES=1 ;;
  --only=*) ONLY="${a#--only=}" ;;
  --only) ;;  # 次の引数で受ける(下で処理)
  -h|--help) sed -n 2,9p "$0"; exit 0 ;;
  *) if [ "${prev:-}" = "--only" ]; then ONLY="$a"; else log_error "不明な引数: $a"; exit 2; fi ;;
esac; prev="$a"; done

parts=("${ALL[@]}")
if [ -n "$ONLY" ]; then IFS=',' read -r -a parts <<< "$ONLY"; fi
for p in "${parts[@]}"; do
  case " ${ALL[*]} " in *" $p "*) ;; *) log_error "不明な部品: $p (使えるもの: ${ALL[*]})"; exit 2 ;; esac
done

[ "$DRY" = 1 ] && log_warn "dry-run: 何も変更しません"
is_ubuntu || log_warn "Ubuntu以外です。aptの部分は動かない可能性があります"

log_info "1/2 依存パッケージ"
apt_ensure zsh git curl tmux mosh

log_info "2/2 dotfiles の部品: ${parts[*]}"
for p in "${parts[@]}"; do
  script="$DOTFILES_DIR/scripts/setup_${p}.sh"
  [ -f "$script" ] || { log_error "$script がありません"; exit 1; }
  if confirm "$p をセットアップしますか?" y; then
    run bash "$script"
  else
    log_info "スキップ: $p"
  fi
done

print_manual_summary
log_success "完了$([ "$DRY" = 1 ] && echo "(dry-run)")。新しい設定を反映するには再ログインしてください。"
