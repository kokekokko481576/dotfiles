#!/bin/bash
# setup_server_recover.sh — 自宅サーバー(kokko-server-pavilion)を、OS初期化後に復帰させるセットアップ。
# 通常のPC用は scripts/setup_pc.sh。こちらは Docker / Tailscale / ufw / systemd / wani 等のサービスまで扱う。
#
#   bash scripts/setup_server_recover.sh --dry-run            何をするかだけ表示(何も変更しない・実機を触らない)
#   bash scripts/setup_server_recover.sh                      対話しながら実行
#   bash scripts/setup_server_recover.sh --yes                確認なしで実行(ufw有効化・自動ログイン等も含むので注意)
#   bash scripts/setup_server_recover.sh --list               ステップ一覧
#   bash scripts/setup_server_recover.sh --only docker,tailscale / --skip ufw,display
#
# ステップ(この順): packages dotfiles docker tailscale ufw datadisk env units compose serve display verify
# 冪等: 入っているものは飛ばし、何度実行しても同じ結果になる。実機の初期化・ディスクのフォーマットは一切しない。
# 秘密情報(.env / APIキー / restic パスワード / Tailscaleログイン)はリポジトリに無い。本人の手作業は最後に一覧表示する。
# 手順書: server/guide/25_サーバー復旧手順.md
set -eu

SELF_DIR=$(cd "$(dirname "$0")"; pwd)
DOTFILES_DIR_DEFAULT=$(cd "$SELF_DIR/.."; pwd)
source "$DOTFILES_DIR_DEFAULT/lib/utils.sh"
source "$DOTFILES_DIR_DEFAULT/lib/setup_common.sh"

DOTFILES_REPO="${DOTFILES_REPO:-https://github.com/kokekokko481576/dotfiles.git}"
DOTFILES_DIR="${DOTFILES_DIR:-$HOME/dotfiles}"
SERVER_DIR="$DOTFILES_DIR/server"
LAN_CIDR="${LAN_CIDR:-192.168.11.0/24}"     # SSH/Samba を許可する自宅LAN
TS_HOSTNAME="${TS_HOSTNAME:-kokko-server-pavilion}"
DATA_UUID="${DATA_UUID:-0c4968b3-f696-408b-82d2-231240772a02}"   # /mnt/data のext4(復旧時は blkid で確認)
STEPS=(packages dotfiles docker tailscale ufw datadisk env units compose serve display verify)
ONLY=""; SKIP=""

while [ $# -gt 0 ]; do case "$1" in
  --dry-run) DRY=1 ;; --yes|-y) YES=1 ;;
  --only) ONLY="$2"; shift ;; --only=*) ONLY="${1#--only=}" ;;
  --skip) SKIP="$2"; shift ;; --skip=*) SKIP="${1#--skip=}" ;;
  --list) printf '%s\n' "${STEPS[@]}"; exit 0 ;;
  -h|--help) sed -n 2,13p "$0"; exit 0 ;;
  *) log_error "不明な引数: $1"; exit 2 ;;
esac; shift; done

selected() {
  local s="$1"
  if [ -n "$ONLY" ]; then case ",$ONLY," in *",$s,"*) ;; *) return 1 ;; esac; fi
  case ",$SKIP," in *",$s,"*) return 1 ;; esac
  return 0
}

# ---------------------------------------------------------------- ステップ

step_packages() {
  apt_ensure git curl ca-certificates gnupg ufw restic python3 python3-venv smartmontools mosh tmux zsh rsync jq
}

step_dotfiles() {
  if [ -d "$DOTFILES_DIR/.git" ]; then
    log_info "dotfiles は取得済み: $DOTFILES_DIR"
    run git -C "$DOTFILES_DIR" fetch --prune origin
    if [ -n "$(git -C "$DOTFILES_DIR" status --porcelain 2>/dev/null)" ]; then
      log_warn "未コミットの変更があるため pull しません(手元の作業を壊さない)"
    else
      run git -C "$DOTFILES_DIR" pull --ff-only
    fi
  else
    run git clone "$DOTFILES_REPO" "$DOTFILES_DIR"
    manual "リポジトリが非公開で認証に失敗した場合: 'gh auth login' か SSH鍵(~/.ssh)を用意してから、DOTFILES_REPO=git@github.com:kokekokko481576/dotfiles.git で再実行"
  fi
}

step_docker() {
  if have docker && docker compose version >/dev/null 2>&1; then log_info "Docker/Compose は導入済み"; else
    log_info "Docker公式のaptリポジトリから導入します"
    run sudo install -m 0755 -d /etc/apt/keyrings
    run sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
    run sudo chmod a+r /etc/apt/keyrings/docker.asc
    if [ "$DRY" = 1 ]; then echo "[dry-run] /etc/apt/sources.list.d/docker.list を作成(公式の手順)"; else
      . /etc/os-release
      echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu ${UBUNTU_CODENAME:-$VERSION_CODENAME} stable" | sudo tee /etc/apt/sources.list.d/docker.list >/dev/null
    fi
    run sudo apt-get update
    run sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
  fi
  # ログのローテーションと live-restore(稼働中のサーバーと同じ設定)
  if [ -f /etc/docker/daemon.json ]; then log_info "/etc/docker/daemon.json は既にあります(上書きしません)"; else
    if [ "$DRY" = 1 ]; then echo "[dry-run] /etc/docker/daemon.json を作成(json-file 10m×3, live-restore)"; else
      printf '{\n  "log-driver": "json-file",\n  "log-opts": {"max-size": "10m", "max-file": "3"},\n  "live-restore": true\n}\n' | sudo tee /etc/docker/daemon.json >/dev/null
    fi
  fi
  run sudo systemctl enable --now docker
  id -nG "$USER" | tr ' ' '\n' | grep -qx docker || { run sudo usermod -aG docker "$USER"; manual "dockerグループに追加しました。ログインし直すと sudo なしで docker が使えます"; }
}

step_tailscale() {
  have tailscale || run bash -c 'curl -fsSL https://tailscale.com/install.sh | sh'
  run sudo systemctl enable --now tailscaled
  if have tailscale && tailscale status >/dev/null 2>&1; then log_info "Tailscale は接続済み"; else
    manual "Tailscaleのログイン: 'sudo tailscale up --hostname=$TS_HOSTNAME' を実行し、表示されたURLをブラウザで開いて承認(アカウントの認証は自動化できません)。MagicDNS と HTTPS 証明書がTailscale管理画面で有効か確認"
  fi
}

step_ufw() {
  # 稼働中のサーバーと同じ方針: 既定は着信拒否、tailnetは全許可、SSH/SambaはLANだけ
  log_info "ufw: 既定deny + tailscale0許可 + LAN($LAN_CIDR)からSSH(22)/Samba(445)"
  run sudo ufw default deny incoming
  run sudo ufw default allow outgoing
  run sudo ufw allow in on tailscale0 comment 'Tailscale full access'
  run sudo ufw allow from "$LAN_CIDR" to any port 22 proto tcp comment 'SSH from LAN only'
  run sudo ufw allow from "$LAN_CIDR" to any port 445 proto tcp comment 'Samba from LAN only'
  local sudoflag=""; [ "$DRY" = 1 ] && sudoflag="-n"   # dry-run ではパスワードを要求しない
  if sudo $sudoflag ufw status 2>/dev/null | grep -q "Status: active"; then log_info "ufw は有効"; else
    if confirm "ufw を有効化します。SSHで接続中の場合、上のルールでLAN/tailnetからは入れます。続けますか?" n; then run sudo ufw --force enable; else manual "ufw が未有効です: 内容を確認して 'sudo ufw enable'"; fi
  fi
}

step_datadisk() {
  # ディスクの初期化・フォーマットは絶対にしない。既存のext4を /mnt/data にマウントするだけ
  run sudo mkdir -p /mnt/data
  if mountpoint -q /mnt/data; then log_info "/mnt/data はマウント済み"; else
    if grep -q "/mnt/data" /etc/fstab 2>/dev/null; then log_info "fstab に /mnt/data あり"; run sudo mount /mnt/data || true; else
      if [ "$DRY" = 1 ]; then echo "[dry-run] fstab に追記: UUID=$DATA_UUID /mnt/data ext4 defaults,nofail 0 2"; else
        if sudo blkid -U "$DATA_UUID" >/dev/null 2>&1 && confirm "fstab に UUID=$DATA_UUID /mnt/data を追記してマウントしますか?" n; then
          echo "UUID=$DATA_UUID  /mnt/data  ext4  defaults,nofail  0  2" | sudo tee -a /etc/fstab >/dev/null
          run sudo mount /mnt/data
        else
          manual "データディスクの接続: 'lsblk -f' で元のデータディスク(ext4)を探し、fstabに '<UUID> /mnt/data ext4 defaults,nofail 0 2' を追記して 'sudo mount /mnt/data'。新品/空のディスクならフォーマットが必要(このスクリプトは行いません)"
        fi
      fi
    fi
  fi
  run sudo mkdir -p /mnt/data/{photos,documents,shared,ai/context,ai/n8n,backup}
  run sudo chown "$USER:$USER" /mnt/data /mnt/data/{photos,documents,shared,ai,backup}
  if [ "$DRY" = 0 ] && [ -d /mnt/data/backup/restic-repo ]; then log_info "resticリポジトリあり: /mnt/data/backup/restic-repo"; else
    manual "データの復旧: ディスクが無事なら上記のマウントだけで写真・文書・DBデータは戻ります。ディスクが初期化されていた場合は、別の場所に保管したresticバックアップから 'restic restore latest --target /' (パスワードは別途保管)。手順は server/guide/10_バックアップ.md と 25_サーバー復旧手順.md"
  fi
}

step_env() {
  if [ -f "$SERVER_DIR/.env" ]; then log_info "server/.env あり(内容は確認しません)"; else
    if [ -f "$SERVER_DIR/.env.example" ]; then run cp -n "$SERVER_DIR/.env.example" "$SERVER_DIR/.env"; run chmod 600 "$SERVER_DIR/.env" || true; fi
    manual "server/.env にAPIキー・パスワード類を設定(リポジトリには入っていません)。復旧元: ①resticバックアップ内の server/.env ②パスワードマネージャ等の控え。Vaultwarden自体がこのサーバー上にある点に注意(オフラインの控えを用意)。項目の説明は server/guide/02_APIキーと.env設定.md"
  fi
}

step_units() {
  # systemd(稼働中と同じ構成): butler-agent / autotagger / backup(→homeserver-backup) / task-agent-daily-plan
  local sd="$SERVER_DIR/scripts/systemd" pair src dst
  for pair in butler-agent.service:butler-agent.service autotagger.service:autotagger.service \
              backup.service:homeserver-backup.service backup.timer:homeserver-backup.timer \
              task-agent-daily-plan.service:task-agent-daily-plan.service task-agent-daily-plan.timer:task-agent-daily-plan.timer; do
    src="$sd/${pair%%:*}"; dst="/etc/systemd/system/${pair##*:}"
    if [ -f "$dst" ] && cmp -s "$src" "$dst"; then log_info "変更なし: $dst"; else run sudo cp "$src" "$dst"; fi
  done
  run sudo systemctl daemon-reload
  run sudo systemctl enable butler-agent.service autotagger.service homeserver-backup.timer task-agent-daily-plan.timer
  log_info "(task-agent-collect/distill/recommend の各timerは現状サーバーでも未有効のため入れていません)"
}

step_compose() {
  [ -f "$SERVER_DIR/.env" ] || { log_warn ".env が無いため compose は起動しません(先に env ステップの手作業を)"; return 0; }
  # 初期化後は /mnt/data/* の権限・所有が変わっていることがあるので、先に確認してから起動
  if confirm "docker compose で全サービスをビルド・起動します(初回は時間がかかります)。続けますか?" y; then
    run bash -c "cd '$SERVER_DIR' && sudo docker compose up -d --build"
  fi
  manual "wani: GitHub Projectsのトークン等は server/.env 側。起動後 http://127.0.0.1:8090/healthz を確認。Sambaユーザーは 'sudo docker exec -it samba smbpasswd -a $USER' で再設定"
  manual "Immich/n8n/Open WebUI/Vaultwarden 等のアプリ内アカウント・Discord Bot・Googleカレンダー連携は、データが無事なら戻ります。新規環境ではログイン/OAuthの再設定が必要(各 server/guide/ 参照)"
}

step_serve() {
  # tailscale serve(稼働中のサーバーと同じマッピング)。tailscale にログインしていないと失敗するので、未接続なら飛ばす
  if ! { have tailscale && tailscale status >/dev/null 2>&1; }; then
    if [ "$DRY" = 1 ]; then log_info "(Tailscale未接続のためdry-runでは表示のみ)"; else log_warn "Tailscale未接続のため serve は飛ばします(接続後に --only serve)"; return 0; fi
  fi
  run sudo tailscale serve --bg --https=443 http://127.0.0.1:5678                      # / → n8n
  run sudo tailscale serve --bg --https=443 --set-path=/wani http://127.0.0.1:8090     # /wani → wani
  run sudo tailscale serve --bg --https=443 --set-path=/.well-known http://127.0.0.1:8090/.well-known
  run sudo tailscale serve --bg --https=8443 http://127.0.0.1:8090                     # wani(ルート。PWA/PC UI)
  run sudo tailscale serve --bg --https=8444 http://127.0.0.1:8222                     # Vaultwarden
  run sudo tailscale serve --bg --tcp=8090 tcp://127.0.0.1:8090                        # Muse等向け tailnet内TCP(wani)
  log_info "確認: tailscale serve status"
}

step_display() {
  # タッチディスプレイ(dotfiles#17)。画面を占有するので、有効化(--enable-kiosk)は本人が決める
  log_info "表示制御とキオスクの導入は server/display/install.sh で行います(--dry-run あり)"
  run bash "$SERVER_DIR/display/install.sh" --dry-run
  manual "タッチディスプレイ: 内容を確認して 'bash $SERVER_DIR/display/install.sh --enable-kiosk' を実行し、sudo手順(udevルール/videoグループ)に従う。実機で消灯・タッチ復帰を確認(server/guide/26_タッチディスプレイ.md)"
}

step_verify() {
  if [ "$DRY" = 1 ]; then echo "[dry-run] docker compose ps / curl /healthz / tailscale serve status / ufw status"; return 0; fi
  have docker && (cd "$SERVER_DIR" && sudo docker compose ps --format '{{.Name}}\t{{.Status}}' 2>/dev/null | head -40) || true
  curl -fsS -m 5 http://127.0.0.1:8090/healthz >/dev/null 2>&1 && log_success "wani: OK (8090)" || log_warn "wani が応答しません"
  have tailscale && tailscale serve status 2>/dev/null | head -12 || true
  sudo -n ufw status 2>/dev/null | head -8 || true
}

# ---------------------------------------------------------------- 実行

[ "$DRY" = 1 ] && log_warn "dry-run: 何も変更しません(ファイル・パッケージ・設定・サービスに触れません)"
[ "$(id -u)" -ne 0 ] || { log_error "rootでは実行しないでください(必要な所だけsudoを使います)"; exit 1; }
is_ubuntu || log_warn "Ubuntu以外です。apt/Docker手順が合わない可能性があります"
log_info "対象: ホスト=$(hostname) / dotfiles=$DOTFILES_DIR / LAN=$LAN_CIDR"

for s in "${STEPS[@]}"; do
  selected "$s" || { log_info "--- スキップ: $s"; continue; }
  log_info "=== $s ==="
  "step_$s"
done

print_manual_summary
log_success "完了$([ "$DRY" = 1 ] && echo "(dry-run: 変更なし)")。次は server/guide/25_サーバー復旧手順.md のチェックリストで確認してください。"
