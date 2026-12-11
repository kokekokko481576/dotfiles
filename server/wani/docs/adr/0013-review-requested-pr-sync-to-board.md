# 0013. レビューすべきPRだけをProjectへ同期し、PRカードとPR詳細(レビュー・コミット・ファイル・チェック)をボードに出す

- Status: Accepted (Claude判断・本人未確認。要件は本人=dotfiles#7、判定ルールは本人指定、同期方式・識別方法は Claude)
- 日付: 2026-12-11
- 決定者: 本人(対象PRの判定ルール、Todo/バイトへ入れる、Review/Done の扱い、issueは入れない)。方式は Claude
- 関係: [ADR 0011](0011-task-board-drag-only-and-detail-peek.md)(ドラッグのみ・カテゴリは詳細内)と [ADR 0012](0012-github-detail-readonly-and-mobile-horizontal-board.md)(詳細は閲覧専用)を維持

## Context
共同開発リポジトリ(Go2_deploy)では、他の人が出した PR のレビューが本人のタスクになる。GitHub の `review-requested` 検索は
「正式にレビュー依頼された PR」しか拾わず、依頼されていない PR(依頼なしで出された、レビュー後に作者が直した等)を見落とす。
一方でそのリポジトリの issue 全件をボードに入れると、本人のタスクではないものが大量に混ざる。

## Decision
1. **対象判定**(`pr_sync.classify`)。リポジトリ(`WANI_REVIEW_REPOS`、既定 `kokekokko481576/Go2_deploy`)の open かつ非 draft で、作者が本人でない PR のうち:
   - レビュー依頼(requested reviewer)が本人 → **Todo**(`requested`)
   - 本人のレビューがまだ無い → **Todo**(`unreviewed`)
   - 本人の最新レビューの後に、作者のコミット/コメント/レビュースレッドへの返信がある → **Todo**(`re_review` = 再レビュー待ち)
   - 本人がレビュー済みで、その後に作者の動きが無い → **Review**(`waiting_author` = 作者対応待ち)
   issue は一切追加しない。本人(`WANI_REVIEW_USER`、未設定ならトークンの持ち主)は GraphQL の `viewer` から取る。
2. **反映**。新規は Project に追加して Status(上記)と カテゴリ「バイト」(`WANI_REVIEW_CATEGORY`)を設定。merge/close された PR は Done へ。
   追加直後は GitHub 側の反映が遅れて一覧に出ないことがあるため、設定はリトライし、それでも失敗したら `setup_done:false` のまま次回同期でやり直す(二重追加しない)。
3. **手動移動の尊重**。同期対象 PR は Project のフィールドを増やさず、`DATA_DIR/review_sync.json`(`item_id` → PR・判定・最後に自動設定した列)で識別する。
   2回目以降は**判定が変わったときだけ**列を動かす(例: Review→Todo=作者が直した、Todo→Review=本人がレビューした)。判定が変わらない間に本人がドラッグした列は上書きしない。
   本人が最初から Project に入れていた PR は「引き取り」扱いで列・カテゴリに触らない。本人が Project から外した PR は再追加しない。merge/close は常に Done。
4. **同期方法**。wani コンテナ内のバックグラウンドスレッドが `WANI_REVIEW_SYNC_MINUTES`(既定30分、0で無効)ごとに実行(起動20秒後に初回)。
   手動は `POST /api/review-sync`(PC の「PR同期」ボタン、スマホのタスク画面ヘッダのボタン)。状態は `GET /api/review-sync`。
   n8n や cron を足さず、既存の「wani が GitHub を直接叩く」構成に合わせた。失敗は `ok:false` と理由を返すだけで、ボード操作は止めない。
5. **GitHub への書き込みは最小**: Project への項目追加と Status/カテゴリの更新のみ(既存の wani と同じ権限)。PR・issue・コメントは変更しない。
6. **PRカード**: PR バッジ・作者・本人のレビュー状況(上記フェーズ)・GitHub のレビュー判定(承認/変更要求/レビュー待ち)・チェック状態(成功/失敗/実行中)。
   移動はドラッグのみ、カテゴリ変更は詳細内、のまま(カードにボタンは足さない)。
7. **PR詳細**(閲覧専用): ADR 0012 の詳細 API に、ブランチ・差分行数・マージ可否、チェック結果、レビュー(承認/変更要求/コメントと本文)、レビューコメント(スレッド: ファイル・行・差分・解決状況)、
   コミット(100件まで)、変更ファイル(100件まで)を追加。上限を超える分は件数を示して「GitHubで確認」と出す。

## Consequences
- 同期の状態ファイルが wani の DATA_DIR にあるため、データ領域を消すと「引き取り」扱いになり自動移動が止まる(Project 側のカードは残る)。
- `review-requested` で拾えない PR も判定ルールで拾える。逆に、本人が見る必要のない PR(例: 他人同士の軽微な PR)も「未レビュー」ならTodoに入る。気になるなら対象リポジトリや判定を絞る。
- レビューの判定は「作者のコミット日時/コメント日時 > 本人の最新レビュー」という近似。force-push で古いコミット日時のままになる場合は再レビュー待ちを検知できない。
- 追跡対象は open PR 50件まで(GraphQL 1ページ)。それを超えるリポジトリは対象外になる。
- 環境変数は既定値で動く。変更したい場合は docker-compose.yml の wani の `environment` に `WANI_REVIEW_*` を足す。
