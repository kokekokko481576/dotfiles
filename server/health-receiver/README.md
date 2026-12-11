# health-receiver

Xiaomi Smart Band 8 → Mi Fitness → Health Connect → 書き出しアプリ(HC Webhook等) →
**この受け口** → SQLite、の最後の区間。
[wysie/health-connect-webhook-receiver](https://github.com/wysie/health-connect-webhook-receiver)
(MIT, commit 8955581)をvendoringしたもの。変更は `src/hcwebhook_receiver/server.py` の
`LOCAL PATCH` 2箇所のみ(`?token=` のログ伏字化、500応答から例外文字列を除去)。

## 構成
- コンテナ `health_receiver`(compose service `health-receiver`、非root・read_only・`restart: unless-stopped`)
- 待ち受け: `127.0.0.1:8787` と tailnet IP `100.95.62.66:8787` のみ(LAN/インターネットには出さない。
  dockerの公開ポートはufwを素通りするため`0.0.0.0`にしない)
- データ: `/mnt/data/ai/health-receiver/health_connect.sqlite`(WAL)
- トークン: `server/.env` の `HCWEBHOOK_TOKEN`(gitignore済み)
- エンドポイント: `GET /health`(認証なし) / `POST /health-connect/koichiro`(`X-Webhook-Token`ヘッダ、または`?token=`)
- テーブル: `raw_events`(SHA256重複排除) `sleep_sessions` `vitals` `sync_log`
  - 睡眠の時刻はUTC(`Z`)で保存される。日付の帰属(起床日=終了日, JST)は読み出し側で変換する

## 操作
```bash
cd ~/dotfiles/server
docker compose up -d health-receiver     # 起動/更新
docker compose stop health-receiver      # 停止
docker logs -f health_receiver           # ログ(件数のみ。トークン/ペイロードは出ない)
python3 health-receiver/bin/last_sleep.py                 # 直近の睡眠を1行JSONで
python3 health-receiver/bin/last_sleep.py --date 2026-11-24   # 起床日指定
# 出力例: {"wake_date": "...", "bed_time": "...", "wake_time": "...", "total_sleep_min": 410}
# データなしなら {"found": false}
```
トークンの確認: `grep ^HCWEBHOOK_TOKEN= ~/dotfiles/server/.env`(チャットやログに貼らない)

## スマホ(HC Webhook)に設定する値
- URL: `http://100.95.62.66:8787/health-connect/koichiro`
- ヘッダ名: `X-Webhook-Token`、値: 上記トークン
- Tailscaleアプリが接続状態であること

## 睡眠集計・助言(bin/)
設定は `bin/sleep_config.json`(目標起床 `target_wake` など。ここを書き換えれば反映される)。
集計対象は `origin`(既定 `com.xiaomi.wearable`=Mi Fitness)のみ。Google Fit系のダミーは `raw_events` の
`data_origin` で除外される(DBからは消さない)。再送/更新は `metadata.id` で束ね、仮眠(120分未満)は除外。
```bash
python3 bin/sleep_stats.py     # 直近7/14/28日+全期間の平均/中央値/ばらつき/平日休日差/最長/ステージ比率
python3 bin/sleep_advice.py    # 今夜の推奨就寝 + 起床ランク(wake_rank)。--no-save で状態を更新しない
```
- 推奨就寝 = 目標起床 - 必要睡眠量(既定450分、主睡眠10件以上で休日中央値に切替) - 入眠潜時15分 - フィードバック調整
- フィードバック: 直近3日連続で目標+30分超の遅起きなら推奨を15分前倒し。調整量は
  `/mnt/data/ai/health-receiver/advice_state.json` に持ち、1日最大±15分(解消時は15分ずつ戻す、上限60分)。同日の再実行では動かない
- 起床ランク: 目標-60分まで大勝利 / 目標まで勝ち / 目標+60分までアウト / それ以降大負け(目標08:00なら07:00/08:00/09:00)
- 平日=月〜金、休日=土日(祝日は未考慮)

## バックアップ
`/mnt/data/ai/health-receiver/health_connect.sqlite*` をコピー(`backup.sh`の対象に入れる場合はWALのため
`sqlite3 DB ".backup out.sqlite"` が安全)。rawが正なので正規化テーブルは作り直し可能。

## トラブル時の確認順序
1. `docker ps | grep health_receiver` が healthy か / `docker logs health_receiver`
2. `curl http://127.0.0.1:8787/health` → 次に `curl http://100.95.62.66:8787/health`
3. スマホ→`tailscale status` で端末がactiveか、URL/ヘッダ/トークン
4. rawは来るが `sleep_sessions` が空 → 実ペイロードを確認しパーサ調整
   (`sqlite3 DB "select payload_json from raw_events order by id desc limit 1"`)。
   パーサは `sleep[]` の `session_start_time|start_time` / `session_end_time|end_time` / `duration_seconds` / `stages[]` を読む
5. 再起動後に立たない → tailscaledがdockerより後に起動していないか(tailnet IPバインドのため)
