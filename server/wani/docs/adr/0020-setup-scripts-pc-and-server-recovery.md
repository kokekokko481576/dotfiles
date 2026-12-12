# 0020. セットアップを「通常PC用」と「サーバー復旧用」に分け、冪等・dry-run・手作業の明示で整える

- Status: Accepted (Claude判断・本人未確認)
- 日付: 2026-12-12
- 決定者: 本人（dotfiles#18）。構成は Claude。

## 調査結果
- 既存: `install.sh`（対話メニュー。PC向けdotfilesのみ）、`scripts/setup_*.sh`（部品）、`server/scripts/setup.sh`（compose起動＋Samba。`.env`/Docker前提で、Tailscale・ufw・systemdの復旧は無い）、`setup-swap.sh` / `setup_gpu_node.sh`。
- サーバーの稼働状態（ufw・tailscale serve・systemd・fstab・Docker設定）はスクリプト化されておらず、記憶と各guideに分散していた。

## Decision
1. `scripts/setup_pc.sh`（通常のUbuntu PC。サーバー設定なし。既存 `setup_*.sh` を非対話でも呼べる。`--dry-run`/`--yes`/`--only`）。`install.sh` は従来どおり残す。
2. `scripts/setup_server_recover.sh`（初期化後のサーバー復帰）。ステップ: packages → dotfiles → docker → tailscale → ufw → datadisk → env → units → compose → serve → display → verify（`--only/--skip/--list`、`--dry-run`）。
   稼働中のサーバーの実設定（ufw規則、`tailscale serve` の割当、systemdユニット名 `homeserver-backup.*`、`daemon.json`、fstab）を再現する。
3. 共通部品は `lib/setup_common.sh`（`run`＝dry-run対応、`confirm`、`manual`＝本人作業の収集と最後の一覧表示、`apt_ensure`＝不足分だけ導入）。
4. **秘密情報はリポジトリに入れない**: `.env`・APIキー・resticパスワード・Tailscaleログイン・GitHub認証は手作業として明示。`.env.example` を雛形にコピーするだけ。
5. **破壊的操作はしない**: フォーマット/パーティション/`ufw reset`/`rm -rf` なし。`/mnt/data` は既存ディスクのマウントのみ（fstab追記は確認つき）。未コミット変更があれば `git pull` しない。実機の初期化は行わない。
6. 手順書は `server/guide/25_サーバー復旧手順.md`。テストは `scripts/tests/`（dry-runのみ実行し、リポジトリ状態が変わらないことを確認）。

## Consequences
- 復旧の最大の穴は**循環**: `.env` と restic パスワードが無いとバックアップが開けない／resticリポジトリが同じディスクにある。オフラインの控えと別ディスクへのコピーが必要（手順書に明記）。
- Tailscale IP（`100.95.62.66`）は再ログインで変わりうる（Muse側の同期URLの更新が必要）。
