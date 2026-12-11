# 金銭機能 実装メモ(Phase 1)

仕様は [money-requirements.md](money-requirements.md)、判断の理由は [adr/](adr/README.md)。ここは「何がどこにあるか」だけ。
実残高・口座番号・認証情報はコード・seed・テストに含めない(テストの金額・名前は全て架空)。

## ファイル
| 場所 | 役割 |
|---|---|
| `src/db.py` | SQLite 接続とマイグレーション。DB パスは `WANI_DB_PATH`(既定 `DATA_DIR/wani.db`) |
| `src/money.py` | 計算(DB に触れない純粋関数): 確定支出控除後残高、日付別予測、定期イベント展開、カード引き落とし日 |
| `src/money_repo.py` | DB アクセス、バリデーション、取り込み(重複照合)、同期状態、監査ログ |
| `src/money_api.py` | `/api/money/*` ルーター(`main.py` から `include_router`) |
| `src/money_ingest.py` | 口座連携の取り込み: MF同期、口座の対応付け、冪等・統合・除外、口座別の鮮度(ADR 0016) |
| `src/csv_import.py` | CSVの解析(文字コード・区切り・ヘッダー・列対応)とプレビュー/取り込み |
| `static/money-sync.js` `.css` | 口座ごとの同期状態カードとCSV取り込みUI(PC・スマホ共通) |
| `static/pc.html` `pc.js` `pc.css` | PC 向け画面(`<アプリURL>/pc.html`)。リボンで「タスク / お金 / 睡眠 / 活動 / 接続」を切替(睡眠・活動は [health-display.md](health-display.md))、予測グラフはホバーで吹き出し、幅に余裕があるときだけ要約を表示。スマホ UI は [mobile-ui.md](mobile-ui.md)(ホーム/タスク/お金/健康/接続のボトムタブ。お金の確認とクイック登録に対応) |
| `tests/` | pytest(一時 DB を使用。本番 DB・実データには触れない) |

## スキーマ(マイグレーション v1)
`accounts`(銀行・現金・カード。カードは締め日・引き落とし日・引き落とし口座。「残したい金額」`safety_level` は任意で初期値0、ADR 0007)/
`balance_snapshots` / `money_events`(`committed_at` と `cashflow_at` を分離、種別 income・expense・transfer・reimbursement、
状態 planned・committed・settled・cancelled)/ `recurring_events`(**固定額のみ**、月次。変動するものは登録不可、ADR 0007)/
`event_sources`(`(source, source_id)` 一意 = 重複取り込み防止キー)/ `sync_states` / `connections`(接続の状態のみ。**認証情報の列は持たない**、v2)/ `audit_log`。
同じ定期イベントの同じ回に確定イベントを 2 つ持てない部分一意インデックスあり。

## 口座連携(ADR 0016 / [money-sync.md](money-sync.md))
- マイグレーション v3: `account_links`(取得元の口座キー↔口座、口座ごとの同期状態)、`ignored_txns`(カード引落・振替・返金)。
- API: `POST ingest/moneyforward[?dry_run]`、`GET sources`、`POST sync/{source}`(失敗・再認証の通知)、`GET csv/profiles`、`POST csv/preview`、`POST csv/import`。
- テスト: `tests/test_money_sync.py`(架空データ)。

## 定期イベントの支払い元(ADR 0017)
- マイグレーション v4: `recurring_events.card_account_id`。カード払いは発生日=利用日→締め日/引落日で引き落とし日→カードの引落口座から出る(`money.forecast`)。
- API: `POST/PATCH recurring` は `account_id`(銀行等。カードIDでも可)または `card_account_id`。PATCH で支払い元・開始日も変更可。`GET recurring` に `card_account_id`。
- UI: PC=登録フォーム(支払い元は種別つき選択)+登録済み一覧(編集/停止)、スマホ=お金画面の「毎月の定期」+編集シート。テスト: `tests/test_recurring_source.py`。

## 定期候補と明細照合(ADR 0018)
- `src/recurring_match.py`: 候補抽出(`candidates`)、取り込み時の照合(`match_event`)、確認待ち(`reviews`/`resolve`)。マイグレーション v5: `recurring_events.aliases`、`money_events.recurring_candidates`。
- API: `GET recurring/candidates`、`GET recurring/reviews`、`POST events/{id}/resolve-recurring`、`POST/PATCH recurring` の `aliases`。取り込み結果に `recurring_linked` / `recurring_review`。
- テスト: `tests/test_recurring_match.py`(架空データ)。

## API(`/api/money`)
- `GET/POST accounts`、`POST snapshots`、`GET balances`
- `GET/POST events`、`PATCH events/{id}`(キャンセル・確定・日付変更・定期イベントへの紐づけ)、`POST events/import`(取り込み用)
- `GET/POST recurring`、`PATCH recurring/{id}`
- `GET conservative?today=`(確定支出控除後残高)
- `GET forecast?start=&end=&days=&include_income=&include_recurring=&include_planned=&include_reimbursement=`
  (日別の残高、期間内イベント、最低残高と日付、口座別の最低・安全水準割れ、合計が最初にマイナスになる日)
- `GET connections`(接続状態・最終同期・再認証要否・取り込み方法。`login_available` は現状常に false)、
  `PATCH connections/{key}`(状態・再認証要否・メモだけ。認証情報は受け付けない)
- `GET sync`、`POST sync/{source}`(経路ごとの最終成功時刻・「未反映の可能性」)、`GET audit`
- 接続キー: `gmail_notice` / `csv_import` / `muse_sync` / `manual`。Muse は `X-Wani-Actor: muse` で `events/import`・`sync/muse_sync` を呼ぶ想定(ADR 0006)
- 書き込みはヘッダ `X-Wani-Actor` を `audit_log` に記録。スナップショットの金額は監査ログに残さない。

## テストの実行
```bash
cd server/wani
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q tests
```
カバー範囲: 保守的残高、カード購入の二重計上防止、定期イベント展開と確定への置換(二重計上なし、DB 一意制約)、
固定額以外の定期イベントの拒否、安全水準の任意化(初期0)、接続一覧、自分名義口座間の振替、日付別予測、最低残高と日付、安全水準割れ、トグル、取り込みの冪等性と重複照合、
同期状態、監査ログ、マイグレーションの冪等性、既存アプリ(`/api/state`・PWA 配信・`/healthz`)との共存。

## 未実装・残課題
- 取り込み経路そのもの(通知メール・明細・CSV)。API(`events/import`、`sync/{source}`)は用意済み。
- 確認待ち(`needs_review`)の一覧・解消 UI。定期イベントと確定イベントの自動照合。
- カード請求明細との突合(請求額と購入合計の照合)。土日祝の引き落とし日繰り延べ。
- PC UI のタスク画面は既存 `/api/state` の読み取り専用表示のみ。カレンダーは未接続。
  睡眠・活動は health-receiver の DB を読み取り専用で参照して表示済み(別ドキュメント: [health-display.md](health-display.md)、ADR 0008)。金銭機能とは連携していない。
- 接続の「ログイン」ボタン(Google OAuth 等)は無効のまま。トークンの保存方法を決めてから実装(ADR 0006)。メール解析・CSV パーサも未実装。
- 購入履歴メール(Amazon 等)・ポイント管理(ADR 0003)。
