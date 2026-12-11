# 0001. wani を作り直さず FastAPI を拡張し、SQLite と PC 向け UI を追加する

- Status: Accepted
- 日付: 2026-12-11
- 決定者: 本人(方針は issue #4)。実装方法は Claude

## Context
- 現行 wani は FastAPI + 素の HTML/CSS/JS のスマホ縦長 PWA/TWA で、保存は JSON ファイル、タスクの正は GitHub Projects V2。
  アプリ認証なし(tailnet 内のみ公開)。稼働中でスマホの 3 モード UI(ぼうけん/リスト/マップ)を日常的に使っている。
- 金銭(口座・予測・定期イベント)は、関係を持つデータ(口座×イベント×スナップショット)と一意制約・トランザクションが必要で、
  JSON ファイルでは二重計上の防止や集計が書きにくい。
- 金銭の確認・入力は PC の広い画面でやりたい(現行 UI は最大幅 480px)。

## Decision
- wani は作り直さず、現行 FastAPI アプリに機能を足す。
- wani 固有データ用に **SQLite**(`WANI_DB_PATH`、既定 `DATA_DIR/wani.db`)を追加する。標準ライブラリの `sqlite3` のみ使い、
  ORM は入れない。スキーマはバージョン付きマイグレーション(`src/db.py`)で管理する。
- 既存の JSON 保存(`store.py`)・GitHub Projects 連携・スマホ UI(`index.html`、`app.js` 等)は変更しない。
  金銭 API は `/api/money/*` の別ルーターとして追加し、`main.py` には import と `include_router` の 2 か所だけ足す。
- PC 向け画面は別ファイル(`static/pc.html` / `pc.js` / `pc.css`)として追加する。ビルド工程は入れない。
- タスクの正は当面 GitHub Projects のまま。SQLite は金銭など wani 固有データから使い始める。

## Consequences
- 良い点: 稼働中のスマホ UI に影響を与えない。一意制約で二重計上を DB 側でも防げる。依存が増えない。
- 悪い点: 状態が JSON と SQLite の二系統になる。`main.py` の編集は避けられないため、未コミット差分がある間は
  同ファイルのコミット時に両方が一緒に入る点に注意が必要。
- 残る課題: `wani.db` のバックアップ(WAL 運用中の SQLite を restic がそのままコピーする点。`sqlite3 .backup` での
  ダンプ追加が望ましい。[本人作業リスト](../user-actions.md))、コンテナの非 root 化(Phase 0)。
- 認証は引き続き追加しない(tailnet は本人の端末のみ)。代わりに書き込みを `audit_log`(`X-Wani-Actor`)に残す。
