# 改善提案（レビュー）

## 目的

00〜08 の既存計画をレビューし，実運用で問題になりやすい点への改善案をまとめる。
既存方針を置き換えるものではなく，追加の検討事項として扱う。
優先度は P0（Phase 1で対応推奨）／P1（Phase 1後半〜Phase 2）／P2（余裕があれば）の3段階。

---

## 1. RAM 7.1GB 環境のOOM対策（関連: 01_hardware.md, 07_services.md）

現サーバーはRAM 7.1GBに対しサービス合計で約2.5GB使用予定だが，Immichのサムネイル生成や
複数サービス同時起動時の瞬間的なメモリスパイクは見積もりに含まれていない。

| 対策 | 内容 | 優先度 |
|-----|------|------|
| swap の確保 | 4〜8GB程度のswapファイルを作成し，OOM Killerによる突然のプロセス終了を防ぐ | ~~P0~~ 完了（2026-07-05）。既に`/swap.img`(4GB)が存在していたため、`scripts/setup-swap.sh`は使わず`/swap2.img`(4GB)を追加作成して合計8GBに拡張（稼働中に既存swapを付け替えるより安全なため） |
| zram 併用 | ディスクI/Oを避けたい場合，swapより先にzram（圧縮メモリ）を検討 | ~~P1~~ 完了（2026-07-24, `zram-tools`導入）。2026-07-05時点でP1保留にしていたが、Vaultwarden/Miniflux/Karakeep/Paperless-ngxの4サービス追加作業中に`free -h`で改めて確認したところswap 8GB中7.9GB使用（当時よりさらに逼迫、`vmstat`のsi/soは依然として数十〜数百程度で深刻なスラッシングではないが余裕が乏しかった）。`/etc/default/zramswap`で`ALGO=zstd`(既定lz4から変更、圧縮率優先)・`PERCENT=50`(RAM の50%=約3.6GB)に設定し`systemctl enable --now zramswap`。既存のディスクswap(8GB)より高優先度(`PRIORITY=100`)で動くため、新規のswap発生はまずzramが吸収する。導入後は空きRAM 180MB→1.2GB、利用可能(available) 2.3→2.9GBまで改善を確認 |
| docker-compose にリソース上限を設定 | 各サービスに `mem_limit` / `cpus` を設定し，1サービスの暴走が他サービスを巻き込まないようにする | ~~P0~~ 完了（2026-07-05, `mem_limit`のみ設定。`cpus`はコア数が少ないため見送り）。**適用直後にn8nがクラッシュループする副作用を確認**：Node.js v24がcgroupのメモリ上限からV8ヒープ上限を自動計算し、512mでは不足してOOM。`NODE_OPTIONS=--max-old-space-size=768`を追加し`mem_limit`を1024mに引き上げて解消（2026-07-05、詳細は`guide/09_トラブルシューティング.md`）。Immichの`healthcheck`も古いAPIパス（`/api/server-info/ping`→`/api/server/ping`）で誤検知していたため同時に修正 |
| Immich MLの明示的無効化 | 顔認識・スマート検索はメモリを多く使うため，Phase 1では `MACHINE_LEARNING_ENABLED=false` 等で明示的に切る | P0（未実施・要検討：機能トレードオフのため実装者の判断待ち。`docker-compose.yml`に`profiles: ["ml"]`のコメントアウト済みの切替スイッチは用意済み） |

### 1.1 実測：デスクトップ兼用機であることのRAMへの影響（2026-07-05深夜）

このマシンがサーバー専用機ではなくデスクトップ機を兼ねている点は`plan/10_dashboard-voice.md`で
既に確認済みだったが（`ps aux`ベース）、今回`vmstat`/`/proc`でswap上位プロセスを確認したところ、
GNOME (`gnome-shell`, `gnome-control-center`) や`vivaldi-bin`（ブラウザ、複数タブ分のプロセス）が
実際にswapを多く消費していることを実測レベルで確認した（詳細は`01_hardware.md`の注意書き参照）。
`vmstat`のsi/soはほぼ0で活発なスワッシングは無く、現時点で緊急degradeではないと判断。
Netdata等の追加監視サービスは，本人が実機をデスクトップとして使っている最中にRAMを奪う
可能性があるため，今回は導入を見送った（`uptime-kuma`によるサービス死活監視で当面は代替）。

## 2. バックアップ戦略の具体化（関連: 00_overview.md, 03_file-server.md）

現状「TBD」のままだが，写真や研究資料が乗る前提であれば早期に方針を固めるべき。

| 項目 | 提案 | 優先度 |
|-----|------|------|
| 3-2-1原則 | データ3部・媒体2種・オフサイト1箇所を最低ラインとする | P0 |
| ツール | `restic` または `borgbackup`（増分・暗号化・重複排除対応）を採用し，`rclone` でクラウド（Backblaze B2等）へ転送 | ~~P1~~ ローカル分は完了（2026-07-05, restic導入。オフサイト転送(rclone等)は新規クラウドアカウントが必要なため未実施＝3-2-1の「1」は未達） |
| 対象 | `/mnt/data/photos`, `/mnt/data/documents`, Immich/PostgresのDBダンプ，`.env`を除く設定ファイル | ~~P0~~ 完了（2026-07-05, `scripts/backup.sh`で実装。対象: photos/documents/immich(実データ)/ai(n8n・butler)/pg_dump/.env含む主要設定。`docker-compose.yml`は既にgit管理下のため対象外） |
| 復元テスト | バックアップを取るだけでなく，四半期に1回程度は実際にリストアできるか検証する | 初回テスト完了（2026-07-05、`restic restore`でDBダンプを復元しSHA256チェックサム一致を確認）。継続的な四半期チェックは今後の運用課題 |
| 自動実行 | 毎日決まった時刻にバックアップを走らせる | ~~新規~~ 完了（2026-07-05, `homeserver-backup.timer`で毎日03:30に自動実行。`scripts/systemd/`にunitファイル配置、`sudo cp scripts/systemd/*.service /etc/systemd/system/; sudo cp scripts/systemd/*.timer /etc/systemd/system/; sudo systemctl daemon-reload; sudo systemctl enable --now homeserver-backup.timer`で再現可能） |
| ディスク健全性監視 | `/dev/sdb`（1.8TB）は単一障害点。`smartmontools`（smartd）でSMART情報を監視し，異常時にDiscord通知 | ~~P0~~ 導入完了（2026-07-05, smartmontools導入・smartd有効化）。**導入直後の初回バックアップで実際に不良セクタを検出**（下記参照）。全体判定は`PASSED`だが過信は禁物。Discord通知はButler Bot起動後に検討 |

### 2.1 新規発見：`/dev/sdb`に不良セクタあり、1ファイルが読み込み不能（2026-07-05）

初回resticバックアップ実行中に以下のファイルで`input/output error`：

```
/mnt/data/immich/library/admin/2025/2025-05/20250531_14948_screen-20250531-224944.mp4
```

`dmesg`で実際のディスクエラーを確認：`critical medium error, dev sdb, sector 1758104, Unrecovered read error`。
`smartctl -a /dev/sdb`のRAW値：

| 属性 | 値 | 意味 |
|-----|-----|------|
| Reallocated_Sector_Ct | 240 | 既に240セクタが交代済み（今回が初めてではない） |
| Current_Pending_Sector | 1 | 再割り当て待ちのセクタが1つ（今回のファイルが該当する可能性） |
| Reported_Uncorrect | 7 | 訂正不能エラーの累積が7件 |
| Power_On_Hours | 9619 | 約1.1年相当の通電時間 |

**この特定のファイルは現状復元不可能**（元データがこの1箇所にしかなく、resticの初回バックアップ対象にも
まだ含まれていない）。スマホ側にオリジナルが残っていればImmichへの再アップロードで復旧可能か確認を推奨。

`Reallocated_Sector_Ct`が240と少なくないため、ディスク全体の劣化トレンドとして継続監視が必要
（`sudo smartctl -a /dev/sdb`で定期確認、増加が続く場合は交換を検討）。**セクタの強制再割り当て
（`dd`等での上書き）はデータ損失リスクがあるため実施していない。**

## 3. 監視・可観測性の追加（関連: 08_security.md）

現計画では「ディスク残量チェック」「Dockerヘルスチェック」程度に留まる。軽量な可視化があると異常検知が早まる。

| ツール | 用途 | メモリ目安 | 優先度 |
|-------|-----|----------|------|
| Uptime Kuma | サービスの死活監視＋Discord/Webhook通知。UIも軽い | 〜100MB | ~~P0~~ 完了（2026-07-05, `docker-compose.yml`に追加。`http://kokko-server-pavilion:3001`で初期設定・監視対象の登録が必要）。**導入直後に監視の意義を実証**：samba・immich-serverの`unhealthy`状態を発見するきっかけになった |

### 3.1 新規発見：sambaコンテナがSMB接続を受け付けていない（~~P0~~ 解決済み、2026-07-05）

Uptime Kuma導入の調査中に発覚。原因は`/var/cache/samba`・`/var/lib/samba`（実体は`/data/cache`・
`/data/lib`＝ホストの`/mnt/data`配下）の所有者が過去の設定のまま`uid 1000`で残っており、
現在`root`で起動するsmbdの厳格な所有者チェックに引っかかって即終了していたため。
`chown -R root:root /data/cache /data/lib`で解消、SMB接続が復旧し60秒間の安定稼働を確認済み。
詳細は`guide/09_トラブルシューティング.md`参照。
| Netdata | リアルタイムのCPU/RAM/ディスク監視。Prometheus+Grafanaより軽量 | 〜150MB | P1 |
| Prometheus + Grafana | 本格的な可観測性がほしくなった段階（Phase 2以降，GPU PC側での運用も検討） | 重い | P2 |

## 4. Docker運用の改善（関連: 07_services.md）

| 提案 | 内容 | 優先度 |
|-----|------|------|
| `restart: unless-stopped` | 全サービスに再起動ポリシーを明記し，サーバー再起動後の自動復旧を保証 | ~~P0~~ 確認済み：全サービスに`restart: always`（`unless-stopped`より強い復旧ポリシー）が既に設定済みだった |
| イメージ更新の自動化方針 | Watchtowerを使う場合も自動適用は避け，「更新可能」をDiscordに通知→手動承認で `docker compose pull && up -d` する運用にする（自動更新による予期せぬ破壊を防ぐ） | P1（`scripts/update.sh`が既に手動承認フローを実現。Discord通知の追加はn8n実装後に検討） |
| `docker compose config` での検証 | compose変更時に構文チェックを通してから適用する習慣をscripts/に組み込む | ~~P1~~ 完了（2026-07-05, `scripts/validate.sh`を追加） |
| ボリュームのバックアップ対象明示 | 名前付きボリューム（Postgres等）もバックアップ対象に含める（bindマウントだけでは漏れる） | ~~P0~~ 完了（`scripts/backup.sh`で対応済みだったことを2026-07-05深夜に確認・本項目のチェック漏れを修正。Postgresは`pg_dump`、`openwebui-data`/`uptime-kuma-data`は一時alpineコンテナ経由でステージングしてresticに含めている。`model-cache`(Immich ML)と`ollama-data`は再ダウンロード可能なキャッシュのため意図的に対象外） |

## 5. ネットワーク・セキュリティの前倒し（関連: 08_security.md）

08_security.mdで「未実施」とされている項目のうち，優先度を上げたほうがよいものがある。

| 項目 | 提案 | 優先度 |
|-----|------|------|
| unattended-upgrades | セキュリティパッチの自動適用は後回しにせずPhase 1から有効化（サーバーが外部接続を持つ以上，パッチ遅延はリスク） | ~~P0~~ 完了（2026-07-05, 既にインストール済みで有効化確認） |
| fail2ban | SSHは鍵認証のみだが，Tailscale外からの直接到達がない構成でも念のため導入（ログの異常検知にも使える） | ~~P1~~ 完了（2026-07-05, インストール・有効化、sshd jail稼働中） |
| SSHのUFW許可範囲 | セキュリティレビューで判明：現状`22/tcp`が`tailscale0`限定ではなく全インターフェースに開いている（`plan/08_security.md`の「外部への直接ポート開放はしない」方針と不整合）。LAN直SSHが不要なら`tailscale0`限定に絞る | ~~P0~~ 完了（2026-07-05, `22/tcp Anywhere`を削除し`192.168.11.0/24`限定に変更。Tailscale障害時のLAN経由復旧手段は維持） |
| Tailscale ACLのタグ運用 | 現状「全デバイス許可」だが，将来スマホ・ロボット・GPU PCが増える前提でタグ（`tag:server`, `tag:robot`等）による通信制御を早めに設計しておくと後の変更が楽 | P1 |

## 6. AIエージェント（執事）の権限スコープ（関連: 04_ai-butler.md）

04_ai-butler.mdの「未決定事項」に挙がっている「ファイル操作の権限スコープ」は，実装前に方針を決めておくべき重要事項。

| 提案 | 内容 | 優先度 |
|-----|------|------|
| 許可リスト方式 | エージェントが操作可能なディレクトリ・コマンドをホワイトリストで明示し，範囲外は拒否 | ~~P0~~ 完了（2026-07-05、`ai/src/agent_tools.py`の`classify_shell`で実装。安全確認済みの読み取り系コマンドのみ自動実行、それ以外は全て要確認という「デノリストでなく許可リスト」方式。詳細: `plan/11_agent-control.md`） |
| 破壊的操作の確認ステップ | ファイル削除・大量移動・Switchbotの家電操作などは，実行前にDiscordで確認を挟む（Yes/No） | ~~P0~~ 完了（2026-07-05、Discordの✅/❌リアクションで承認、5分タイムアウトで却下扱い。Switchbot連携自体は未実装のため対象外） |
| 監査ログ | エージェントが実行した操作（誰が指示し，何を実行したか）を`/mnt/data/ai/context/`にログとして残す。誤動作時の追跡・説明責任のため | ~~P1~~ 完了（2026-07-05、`/mnt/data/ai/context/agent_audit.jsonl`にJSONLで記録、resticの日次バックアップ範囲内） |
| Dry-runモード | 新しいツール連携を追加した際は，まず実際に変更せず「実行予定の内容」だけ返すモードでテストする | 見送り（上記の確認ステップが実質的に「実行予定の内容を提示してから実行する」という同等の効果を持つため、別モードとしては未実装） |

**実装メモ（2026-07-05）**: 上記に加えて，ホストのシェル/ファイル操作を実際に行う実行部分
（`scripts/agent_executor.py`）は，Discord/LLM APIと直接やり取りするbutler-botコンテナとは
分離し，ホスト上でkokkoユーザーのsystemdサービスとして常駐、Unixソケット経由でのみアクセスさせる
構成にした（コンテナ側の攻撃面から実行権限を切り離す狙い）。有効化には`.env`への
`DISCORD_OWNER_ID`設定とBotロールへの「Add Reactions」権限付与が必要（いずれも実施者の手動作業）。

## 7. GPU推論ノード連携の効率化（関連: 01_hardware.md, 04_ai-butler.md, guide/22）

自作PCではなく既存のRTX3050Tiラップトップをdual boot化して転用する形で2026-07-27に実装
（当初docsではRTX3060Ti(8GB)と誤記していたが、実機はRTX3050Ti(4GB)。2026-08-01訂正、
詳細: `01_hardware.md`）。

| 提案 | 内容 | 優先度 |
|-----|------|------|
| Wake-on-LAN | 現サーバーからGPU推論ノードへWoLパケットを送り，Ollama利用時に自動起動できるようにする | 却下（2026-07-27。この機体はACアダプタの供給を上回る負荷が続くとバッテリーが減る電源事情があり，遠隔での電源ON/OFF自動化は追加の負荷・事故要因になるため見送り。アイドル〜軽負荷なら繋ぎっぱなしで問題ないため，普段からLinux側を起動しておく運用で代替。詳細: guide/22） |
| ヘルスチェック連携 | Butler BotがOllamaエンドポイントの疎通を確認し，GPU推論ノード停止中はGemini APIへ自動フォールバックする処理を実装 | ~~P1~~ 完了（2026-07-27。専用のヘルスチェックコードは書かず，litellmの`ollama-thirdwave-qwen2.5:7b`モデルに`fallbacks: [gemini-2.5-flash-vertex]`を設定し，`num_retries: 1`/`request_timeout: 30`で短時間に自動切替する構成にした。deepseek-chatと同じ実証済みパターンの再利用） |

## 7.1 Dockerログローテーション（新規発見・完了、2026-07-05）

`/etc/docker/daemon.json`が存在せず、コンテナログ（json-file driver）にサイズ上限がなかった
＝理論上無制限に肥大化しディスクを圧迫するリスクがあった。以下を追加し`systemctl restart docker`で反映：

```json
{
  "log-driver": "json-file",
  "log-opts": { "max-size": "10m", "max-file": "3" },
  "live-restore": true
}
```

`live-restore: true`により、今後dockerdが再起動してもコンテナは稼働を継続する
（今回の変更適用時は`live-restore`自体が無かった状態からの初回反映だったため、全コンテナが
一度再起動された。数秒で全て復旧・正常化を確認済み）。

## 8. ドキュメント運用

- 本ファイルのように，各カテゴリの改善案には優先度（P0/P1/P2）を付けると，Phase 1で着手すべき順序が明確になる。
- 対応が完了した項目は各該当ファイル（01〜08）側にチェック済みとして反映し，本ファイルからは取り消し線または削除で整理する。
