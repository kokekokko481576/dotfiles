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

## レビュー依頼PRの同期(ADR 0013 / dotfiles#7)
- 対象: `WANI_REVIEW_REPOS`(既定 `kokekokko481576/Go2_deploy`)の open・非draft・作者が本人でないPRのうち、依頼あり/未レビュー/本人のレビュー後に作者の動きあり → **Todo/バイト**、レビュー済みで作者対応待ち → **Review**、merge/close → **Done**。issueは入れない。
- 同期: wani内のスレッドが30分ごと(`WANI_REVIEW_SYNC_MINUTES`、0で無効)+手動 `POST /api/review-sync`(PCの「PR同期」/スマホ上部の「PR同期」)。`GET /api/review-sync` で最後の結果。
- 識別: `DATA_DIR/review_sync.json`。判定が変わった時だけ列を動かし、本人の手動移動は判定が同じ間は上書きしない。既存項目は引き取り(触らない)、外した項目は再追加しない。
- 表示: カードに PRバッジ・@作者・フェーズ(再レビュー待ち/未レビュー/作者対応待ち)・レビュー判定・チェック状態。詳細にブランチ・差分・チェック結果・レビュー・レビューコメント(スレッド)・コミット・変更ファイル。

## 絞り込み(ADR 0014 / dotfiles#8)
- カテゴリ: チェックボックス(チェック=表示)+プリセット(すべて/バイト以外/バイトのみ)。初期は「バイト以外」。端末ごとに `localStorage`(`wani.taskFilter.v1`: 除外リストと検索文字列)へ保存し、保存済みがあればそれを優先。PCは1行、スマホは折りたたみ(「カテゴリ: バイト以外(N件非表示)」)。
- 検索の書き方: `語1 語2`=AND / `NOT 語` / `-語` / `-"句"` / `"a b"`(句)。例: `研究 -PR`、`NOT riku0622`、`-"論文 improve"`。対象はタイトル・repo・カテゴリ・ラベル・#番号・状態・作者・同期フェーズ・レビュー判定・チェック状態。`PR`/`issue`/`draft` は種別にだけ一致。
- カテゴリと検索はAND。右上3カウントはこの範囲(要対応フィルタは含めない)で数える。実装は `task-board.js` の純関数(PC/スマホ共通)。
- チェックボックスの並び替え(ADR 0021 / dotfiles#20): 各項目左のハンドル「⠿」をドラッグ(PC=マウス、スマホ=タッチ。キーボードは ←↑→↓)。並びは端末ごとに `wani.cat.order` へ保存(絞り込み設定とは別キー)。ラベルのクリックでチェック切替、ハンドルのドラッグで移動と役割を分けている。プリセット・件数・NOT検索は並びに依存しない。実装は `cat-sort.js`(DOM)+ `task-board.js`(`orderKeys` 等)。
- 「すべて解除」プリセット(ADR 0022 / dotfiles#21): 全カテゴリを除外にする。1カテゴリだけ見るには「すべて解除」→見たいカテゴリをチェック。全解除中は注意帯「すべてのカテゴリが非表示です…」を表示(`WaniTasks.allHidden`)。

## API 要点
- 状態変更 `{status, check_wip:true, force:false}`: 上限超過なら 409 `{code:"wip_limit", category, limit, current, message}`。`force:true` で実行。`check_wip` なしは従来どおり。
- `GET /api/capacity`: `target`/`done_today`/`remaining`/`hints`/`sleep`/`method`/`caveat`。実績不足なら `target:null`。

## 確認結果(開発環境・モックデータと実データ読み取り)
- テスト: `python -m pytest tests` 90件(うちPR同期・PR詳細・PRバッジ・UI配線)。node があれば `task-board.js` の純関数も検証。
- PC 1400px: 6列が横並び、横スクロールなし。WIP警告ダイアログ、昇格・ドラッグ・追加・絞り込み・検索を操作確認。
- スマホ 360/412px: 横スクロールなし、全ボタン44px以上(自動計測で小さいターゲット0件)、WIP警告シート、🎮との往復を確認。
- 実データ(Project #48, 40件)は読み取り専用でレイアウト確認のみ(書き込み操作は未実施)。

## 見た目(ADR 0015 / dotfiles#9)
- 白ベース固定。PC(1400px)の タスク/お金/睡眠/活動、スマホ(412px)の ホーム/タスク/健康 を確認。列・カード・ドロワーは白で、枠線+影で区切る。ドラッグ・絞り込み・PR表示は変更なし。

## 残課題
- 実機(Pixel 7a)確認、タスクの大きさの扱い、実績が溜まるまで目安が出ない点([user-actions.md](user-actions.md) H)。

追記(ドラッグ統一後): PC 1400px でドロップ・WIP警告・詳細ドロワー編集・カウント連動、スマホ 360px で合成タッチによる長押し→ゾーンドロップ・スクロール誤判定なし・詳細シートを確認。実機タッチは未確認。

追記(ADR 0012): 実GitHub(Project #48)で詳細APIを読み取り確認(本文・コメント・参照イベントが取得できた)。スマホ360pxで横ボード・長押しドラッグ・右端での自動スクロール(約588px/0.7秒)・Reviewへのドロップ・WIP警告・詳細シート、横スクロールなしを確認。実機タッチは未確認。

追記(ADR 0013): 実GitHub(Go2_deploy)で対象判定を確認(#95・#94=再レビュー待ち/#98・#88=未レビュー→Todo、#97・#96=作者対応待ち→Review)。6件をProjectへ追加しTodo/Review・カテゴリ「バイト」を確認、2回目の同期は変更0件(冪等)。
PR詳細APIは実PR(#95 / #97 / #88)で本文・レビュー・レビュースレッド・コミット・変更ファイルを読み取り確認(このリポジトリにはCIがなくチェック結果は空)。PC 1500px とスマホ 412px でカードのバッジ・詳細のPRセクションを確認。

追記(ADR 0014): PC 1400px・スマホ 412px で、初期「バイト以外」(24件中17件)、チェックで即反映、検索 `-研究 NOT 未分類`、再読み込み後の維持(localStorage)、カウント連動、スマホの折りたたみ/展開を確認。
