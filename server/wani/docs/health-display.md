# 睡眠・活動表示 実装メモ

判断の理由は [ADR 0008](adr/0008-health-data-read-only-from-health-receiver-sqlite.md)。ここは「何がどこにあるか」だけ。
データの受け口(health-receiver)側の仕様・運用は [../../health-receiver/README.md](../../health-receiver/README.md)。

## データの流れ
Mi Fitness → Health Connect → HC Webhook → `health-receiver`(別コンテナ)→ `health_connect.sqlite`(`raw_events` が正)
→ wani が**読み取り専用**で参照(`/health:ro`、`/app/health_bin:ro`)→ `/api/sleep/summary`・`/api/activity/summary` → PC 画面。
wani に睡眠・活動のテーブルは無い。

## ファイル
| 場所 | 役割 |
|---|---|
| `src/sleep_api.py` | `GET /api/sleep/summary?days=`。`health-receiver/bin` の `sleep_common`・`sleep_stats`・`sleep_advice` を再利用 |
| `src/activity_api.py` | `GET /api/activity/summary?days=`。歩数・活動カロリー・距離(日別合計)と心拍(Mi Fitness のみ) |
| `static/pc.*` | リボンの「睡眠」「活動」タブ。グラフは素の SVG、ホバーで詳細 |
| `../health-receiver/bin/last_sleep.py` | `stage_segments`(ステージの時系列)を追加。既存の集計は不変 |
| `tests/test_sleep.py` `tests/test_activity.py` | 一時 SQLite で検証。本番データには触れない |
| `docker-compose.yml` | wani サービスに DB ディレクトリと `bin/` の read-only マウント |

環境変数: `HEALTH_DATA_DIR`(既定 `/health`)、`HEALTH_BIN_DIR`(既定 `/app/health_bin`)、`HEALTH_PERSON`(既定 `koichiro`)。

## 睡眠
- 対象は Mi Fitness(`com.xiaomi.wearable`)のみ。Google Fit 系のダミーは除外。日付は**起床日(JST)**。仮眠(120分未満)は除外。
  同じセッションの再送は `metadata.id` で束ね、後から届いたものを採用。
- 表示: 昨夜のリング(必要量に対する達成率)、就寝→起床、睡眠負債、今夜の推奨就寝、起床ランク、
  ステージの時系列(覚醒/レム/浅い/深い。ホバーで時刻・段階・長さ)、週の積み上げ棒(クリックでその夜に切替)、
  傾向表(7/14/28日/全期間)。
- 必要量・推奨就寝・ランクは `bin/sleep_advice.py` の計算(設定は `bin/sleep_config.json`)。wani からは助言の状態を更新しない。

## 活動
- 歩数・活動カロリー・距離は書き出しアプリが送る**日別合計**(`start_time` の日付に帰属)。同じ日は新しい受信(`raw_events.id` が大きい方)を採用。
- **出所(`data_origin`)が付かない**ため、スマホの歩数が混ざる可能性がある(バンド非装着の日にも歩数が出る)。画面に注記を出している。
- 心拍は Mi Fitness 由来のみ。日別の最小/平均/最大。最終受信日時を表示する(2026-12-11 時点で 11/27 06:34 のまま止まっている)。
- 歩数リングの 8,000 歩は表示用の仮の目安(判定には使わない)。活動カロリーは基礎代謝を含まない。

## スマホ画面
スマホ UI の「健康」タブ(睡眠 / 活動の切替)も同じ API を使う。構成と判断は [mobile-ui.md](mobile-ui.md)、[ADR 0009](adr/0009-mobile-ui-bottom-tabs-keep-legacy-task-app.md)。

## 障害時
マウント欠如・DB エラー等では API は `available: false`(理由は例外の型名のみ)を返し、画面にバナーを出す。他のタブ・API は動き続ける。

## 未実装・残課題
- SpO2・HRV・運動セッション・体組成などは未受信のため未対応。
- 歩数の出所の切り分け、心拍の受信停止の調査(本人作業。[user-actions.md](user-actions.md) F)。
- 読み取りごとに `raw_events` を走査する(件数が増えたらキャッシュ等を検討)。
