# wani (ワニ博士)

GitHub Projects V2 連携のたまごっち風タスク管理 PWA/TWA。タスクの正は GitHub Project、
気分・日次履歴などローカル状態は JSON で保持する。2026-12 から金銭機能(SQLite)と PC 向け画面を追加中。睡眠・活動は health-receiver の DB を読み取り専用で表示する。

## 構成(現行)
- バックエンド: Python 3.12 + FastAPI(`src/`)。フロントエンド: 素のHTML/CSS/JS(`static/`)
  - スマホ UI: `index.html`(ボトムタブ: ホーム / タスク / お金 / 健康 / 接続。タスクは従来の ぼうけん/リスト/マップ の 3 モード)。PC UI: `pc.html`(タスク / お金 / 睡眠 / 活動 / 接続)
- 見た目: 白ベース固定(背景は極薄グレー、カード/列は白、境界線と影で区切る。ダークテーマなし)。配色は CSS 変数に集約([ADR 0015](docs/adr/0015-white-base-ui.md))
- 実行時データ: `/mnt/data/ai/wani/`(コンテナ内 `/app/data`)。既存は JSON、金銭は SQLite(`wani.db`、`WANI_DB_PATH` で変更可)
- 配信: Docker Compose(service `wani`、ポート8090、`127.0.0.1` のみ)+ Tailscale Serve(tailnet内のみ)。アプリ認証なし
- Android: Bubblewrap の TWA(`twa/`、`tools/build_apk.sh`)
- 設定・利用手順: [../guide/13_ワニ博士アプリ設定.md](../guide/13_ワニ博士アプリ設定.md)

## 開発
```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q tests        # 一時 DB を使う。本番データには触れない
```

## ドキュメント
- [金銭機能 要件(確定仕様)](docs/money-requirements.md) — 関連 issue: kokekokko481576/dotfiles#4
- [金銭機能 実装メモ](docs/money-implementation.md) — ファイル構成、API、テスト、未実装
- 定期イベント: 支払い元は登録済みの銀行口座・カードから選択(カード払い対応)。[ADR 0017](docs/adr/0017-recurring-payment-source-select.md)、関連 issue: dotfiles#12
- 定期の候補(過去明細から)と明細照合(別名・確認待ち): [ADR 0018](docs/adr/0018-recurring-candidates-and-statement-matching.md)、関連 issue: dotfiles#13
- [口座連携(MF同期・CSV取り込み)](docs/money-sync.md) — Muse向けの同期API仕様・CSV。関連 issue: dotfiles#10 / #11
- [スマホUI 実装メモ](docs/mobile-ui.md) — ボトムタブ構成、使うAPI、確認結果、残課題(設計判断は [ADR 0009](docs/adr/0009-mobile-ui-bottom-tabs-keep-legacy-task-app.md))
- [タスクボード 実装メモ](docs/task-board.md) — 列の意味・上限・目安の計算・レビュー依頼PRの同期・絞り込み(チェックボックス/NOT検索)・API・確認結果(設計判断は [ADR 0010](docs/adr/0010-task-board-ui-wip-limits-and-daily-capacity.md)・[ADR 0011](docs/adr/0011-task-board-drag-only-and-detail-peek.md)・[ADR 0012](docs/adr/0012-github-detail-readonly-and-mobile-horizontal-board.md)・[ADR 0013](docs/adr/0013-review-requested-pr-sync-to-board.md)・[ADR 0014](docs/adr/0014-category-checkbox-filter-and-not-search.md)・[ADR 0021](docs/adr/0021-category-checkbox-reorder.md)・[ADR 0022](docs/adr/0022-category-clear-all-preset.md))
- [睡眠・活動表示 実装メモ](docs/health-display.md) — データの流れ、API、計算方法、残課題(設計判断は [ADR 0008](docs/adr/0008-health-data-read-only-from-health-receiver-sqlite.md))
- [ADR 一覧(設計判断の記録)](docs/adr/README.md)
- [本人作業リスト](docs/user-actions.md) — 認証・実データ入力・本番反映など、本人だけができる作業
