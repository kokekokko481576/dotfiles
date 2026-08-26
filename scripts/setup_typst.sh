#!/bin/bash
DOTFILES_DIR=$(cd "$(dirname "$0")/../"; pwd)
source "$DOTFILES_DIR/lib/utils.sh"

log_info "Setting up Typst..."

# typst 本体（コンパイラ / CLI）のインストール
if command -v typst >/dev/null 2>&1; then
    log_info "typst is already installed ($(typst --version))."
elif [ "$(uname)" = "Darwin" ] && command -v brew >/dev/null 2>&1; then
    log_info "Installing typst via Homebrew..."
    brew install typst
elif command -v apt >/dev/null 2>&1; then
    log_info "Installing typst via apt..."
    sudo apt update
    sudo apt install -y typst || log_warn "apt に typst が見つかりませんでした。https://github.com/typst/typst#installation を参照して手動インストールしてください。"
elif command -v cargo >/dev/null 2>&1; then
    log_info "Installing typst via cargo..."
    cargo install --locked typst-cli
else
    log_warn "typst の自動インストールに使えるパッケージマネージャが見つかりませんでした。"
    log_warn "https://github.com/typst/typst#installation を参照して手動インストールしてください。"
fi

# tinymist（Typst 用 LSP。VSCode 拡張機能にも同梱されるが、Neovim側の補完/診断用に別途入れる）
if command -v tinymist >/dev/null 2>&1; then
    log_info "tinymist is already installed."
elif [ "$(uname)" = "Darwin" ] && command -v brew >/dev/null 2>&1; then
    log_info "Installing tinymist via Homebrew..."
    brew install tinymist
elif command -v cargo >/dev/null 2>&1; then
    log_info "Installing tinymist via cargo..."
    cargo install --locked tinymist
else
    log_warn "tinymist の自動インストールをスキップしました（Neovimでの補完/診断が使えません）。"
    log_warn "VSCode は tinymist 拡張機能に本体が同梱されるので、この警告は無視して大丈夫です。"
fi

log_success "Typst setup complete!"
log_info "サンプル原稿: $DOTFILES_DIR/typst/jasnaoe/main.typ (typst watch main.typ で確認できるよ)"
