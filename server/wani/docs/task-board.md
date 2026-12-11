# タスクボード 実装メモ

設計判断は [ADR 0012](adr/0012-github-detail-readonly-and-mobile-horizontal-board.md)(GitHub詳細・スマホ横ボード)、[ADR 0010](adr/0010-task-board-ui-wip-limits-and-daily-capacity.md)(ルール・目安)と [ADR 0011](adr/0011-task-board-drag-only-and-detail-peek.md)(ドラッグ統一・詳細サイドピーク)。

## 構成
- `src/task_rules.py`: 列・上限・放置日数・目安の計算(純関数)。
- `src/github_tasks.py`: カテゴリ/期限/更新日の取得、`create_task`(category/status/due)、`update_category`、`done_dates`。
- `src/main.py`: `/api/state`(+`categories`,`rules`)、`POST /api/tasks`、`POST /api/tasks/{id}/status`(`check_wip`,`force`)、`POST /api/tasks/{id}/category`、`GET /api/capacity`。
- `static/task-board.js`: PC/スマホ共通ロジック(`window.WaniTasks`)。`pc.js`(ボード)、`mobile.js`(`m-tasks`)。

## 操作(ADR 0011)
- 状態変更はドラッグのみ。PC=列へドロップ。スマホ=カードを350ms長押し→画面上部の6つの列ゾーンへドロップ(離した位置がゾーン外なら取消)。
- カード/タップで詳細(PC右ドロワー、スマホ大型シート)。カテゴリ・期限は詳細で編集、状態は表示のみ。
- 要対応カウントはカテゴリ・検索の絞り込み範囲で集計(`WaniTasks.scope`)。カウントのタップ絞り込みは併用(AND)。
- `/api/state` の各タスクに `body`(先頭2000文字)を追加。

## 詳細(GitHubの情報。ADR 0012)
- `GET /api/tasks/{id}/detail?comments_after=&timeline_after=&fresh=`: 本文全文、コメント(30件ずつ)、タイムライン(参照・関連コミット・クローズ元・PR紐づけ。50件ずつ)、ラベル/担当者/作成者/日時。失敗は 502(理由つき)/404。サーバー120秒・ブラウザ60秒キャッシュ。**閲覧専用**(コメント投稿なし)。
- 表示: `task-detail.js`(PC/スマホ共有)、Markdownは `md.js`(innerHTML不使用、リンクはhttp/httpsのみ)。
- スマホ: `m-board`(scroll-snap)。自動スクロールの定数は `mobile.js` の `EDGE`(56px)/`MAXV`(16px/フレーム)。

## API 要点
- 状態変更 `{status, check_wip:true, force:false}`: 上限超過なら 409 `{code:"wip_limit", category, limit, current, message}`。`force:true` で実行。`check_wip` なしは従来どおり。
- `GET /api/capacity`: `target`/`done_today`/`remaining`/`hints`/`sleep`/`method`/`caveat`。実績不足なら `target:null`。

## 確認結果(開発環境・モックデータと実データ読み取り)
- テスト: `python -m pytest tests` 61件。node があれば `task-board.js` の純関数も検証。
- PC 1400px: 6列が横並び、横スクロールなし。WIP警告ダイアログ、昇格・ドラッグ・追加・絞り込み・検索を操作確認。
- スマホ 360/412px: 横スクロールなし、全ボタン44px以上(自動計測で小さいターゲット0件)、WIP警告シート、🎮との往復を確認。
- 実データ(Project #48, 40件)は読み取り専用でレイアウト確認のみ(書き込み操作は未実施)。

## 残課題
- 実機(Pixel 7a)確認、タスクの大きさの扱い、実績が溜まるまで目安が出ない点([user-actions.md](user-actions.md) H)。

追記(ドラッグ統一後): PC 1400px でドロップ・WIP警告・詳細ドロワー編集・カウント連動、スマホ 360px で合成タッチによる長押し→ゾーンドロップ・スクロール誤判定なし・詳細シートを確認。実機タッチは未確認。

追記(ADR 0012): 実GitHub(Project #48)で詳細APIを読み取り確認(本文・コメント・参照イベントが取得できた)。スマホ360pxで横ボード・長押しドラッグ・右端での自動スクロール(約588px/0.7秒)・Reviewへのドロップ・WIP警告・詳細シート、横スクロールなしを確認。実機タッチは未確認。
