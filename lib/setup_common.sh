#!/bin/bash
# setup_common.sh — setup_pc.sh / setup_server_recover.sh 共通の部品(source して使う)。
# 前提: 呼び出し側が DRY(0/1) と YES(0/1) を決めている。lib/utils.sh の log_* を使う。

DRY="${DRY:-0}"
YES="${YES:-0}"
STEP_RESULTS=()

# 実行(--dry-run のときは表示だけ)。コマンドを引数で渡す: run sudo apt install -y foo
run() {
    if [ "$DRY" = 1 ]; then echo -e "${COLOR_YELLOW}[dry-run]${COLOR_RESET} $*"; return 0; fi
    echo "+ $*"; "$@"
}

# 確認(--yes なら常に y。dry-run では聞かない)
confirm() {
    [ "$DRY" = 1 ] && return 0
    [ "$YES" = 1 ] && return 0
    ask_yes_no "$1" "${2:-n}"
}

# 本人の作業が必要な箇所を目立つ形で表示し、最後の一覧にも載せる
MANUAL_NOTES=()
manual() {
    log_warn "【本人の作業】$1"
    MANUAL_NOTES+=("$1")
}

have() { command -v "$1" >/dev/null 2>&1; }

# apt の不足パッケージだけ入れる(冪等)
apt_ensure() {
    local missing=() p
    for p in "$@"; do dpkg -s "$p" >/dev/null 2>&1 || missing+=("$p"); done
    if [ ${#missing[@]} -eq 0 ]; then log_info "apt: 必要なパッケージは揃っています ($*)"; return 0; fi
    log_info "apt: 不足 ${missing[*]}"
    run sudo apt-get update
    run sudo apt-get install -y "${missing[@]}"
}

print_manual_summary() {
    [ ${#MANUAL_NOTES[@]} -eq 0 ] && return 0
    echo ""
    log_warn "=== 本人の手作業が必要な項目 (${#MANUAL_NOTES[@]}件) ==="
    local i=1 n
    for n in "${MANUAL_NOTES[@]}"; do echo "  $i. $n"; i=$((i+1)); done
}

is_ubuntu() { [ -r /etc/os-release ] && . /etc/os-release && [ "${ID:-}" = "ubuntu" ]; }
