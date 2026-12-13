# ADR (Architecture Decision Records)

wani の設計判断のうち、**後から理由を追う価値があるもの**だけを残す。正本はこのリポジトリ内の ADR
(GitHub issue #4 のコメントには要約とここへの参照だけを置く)。小さな実装判断(変数名、軽微な仕様の補完など)は
ADR にせず、コードのコメントか `docs/money-implementation.md` に書く。

## 一覧

| # | タイトル | Status |
|---|---|---|
| [0001](0001-extend-fastapi-add-sqlite-and-pc-ui.md) | wani を作り直さず FastAPI を拡張し、SQLite と PC 向け UI を追加する | Accepted |
| [0002](0002-two-balance-metrics.md) | 金銭は「確定支出控除後残高」と「日付別予測残高」を分ける | Accepted |
| [0003](0003-account-money-first-no-moneyforward-dependency.md) | マネーフォワードME だけに依存せず、口座関連金銭を先に実装しポイントは拡張にする | Accepted |
| [0004](0004-snapshot-is-the-balance-baseline.md) | 残高スナップショットを基準にし、`cashflow_at` が基準日以前のイベントは数えない | Accepted (Claude判断・本人未確認) |
| [0005](0005-import-dedup-keep-and-count-uncertain.md) | 取り込みの重複は「確実なら統合、不確実なら残して数える(確認待ち)」 | Accepted (Claude判断・本人未確認) |
| [0006](0006-no-credential-scraping-use-notices-csv-manual-muse.md) | 認証情報を預かるスクレイピングを標準経路にせず、通知メール・CSV・手動・Muse経由を組み合わせる | Accepted |
| [0007](0007-fixed-amount-recurring-only-safety-level-optional.md) | 定期イベントは固定額のみ、安全水準は任意設定(初期値0円) | Accepted (ADR 0002 の一部を更新) |
| [0008](0008-health-data-read-only-from-health-receiver-sqlite.md) | 睡眠・活動は health-receiver の SQLite を正とし、wani は読み取り専用で参照する(専用テーブルなし、障害時は他機能を止めない) | Accepted (Claude判断・本人未確認) |
| [0009](0009-mobile-ui-bottom-tabs-keep-legacy-task-app.md) | スマホUIはボトムタブ(ホーム/タスク/お金/健康/接続)で拡張し、既存のタスクアプリはそのまま残す | Accepted (Claude判断・本人未確認) |

関連: [金銭要件](../money-requirements.md) / [金銭機能の実装メモ](../money-implementation.md) / [睡眠・活動表示の実装メモ](../health-display.md) / [スマホUIの実装メモ](../mobile-ui.md) /
[本人作業リスト](../user-actions.md)

## 書き方
- ファイル名: `NNNN-短い英語のslug.md`(連番、欠番を作らない)。1ファイル1判断。
- 見出しは `Status / Context / Decision / Consequences`。日付(判断日)と、誰が決めたか(本人 / Claude)を書く。
- Status: `Proposed` → `Accepted` → (後で覆すなら) `Superseded by NNNN`。覆すときは古いADRを消さず、新しいADRを足して Status だけ更新する。
- 本人の指示で決まったものは「Accepted」、Claude が「そりゃそうする」「ベストプラクティス」で決めたものは
  `Accepted (Claude判断・本人未確認)` とし、本人が不満なら変更する前提にする。
| [0010](0010-task-board-ui-wip-limits-and-daily-capacity.md) | タスクUIを列ボード+状態遷移ボタンに作り直し、In Progress上限と「今日の目安」を入れる | Accepted (Claude判断・本人未確認) |
| [0011](0011-task-board-drag-only-and-detail-peek.md) | タスクボードの状態変更はドラッグに統一し、詳細はサイドピークで開く(Projects寄せ) | Accepted (Claude判断・本人未確認) |
| [0012](0012-github-detail-readonly-and-mobile-horizontal-board.md) | タスク詳細にGitHubの情報を閲覧専用で出し、スマホもPCと同じ横スクロールボードにする | Accepted (Claude判断・本人未確認) |
| [0013](0013-review-requested-pr-sync-to-board.md) | レビューすべきPRだけをProjectへ同期し、PRカードとPR詳細(レビュー・コミット・ファイル・チェック)をボードに出す | Accepted (Claude判断・本人未確認) |
| [0014](0014-category-checkbox-filter-and-not-search.md) | カテゴリ絞り込みをチェックボックス式にし、検索にNOT(除外)を入れる。初期状態は「バイト以外」 | Accepted (Claude判断・本人未確認) |
| [0015](0015-white-base-ui.md) | UIを白ベース固定にする(背景は極薄グレー、カード/列は白、境界線と影で区切る。ダークは廃止) | Accepted (Claude判断・本人未確認) |
| [0016](0016-moneyforward-sync-and-csv-import.md) | 口座連携はMuse経由のマネーフォワードME同期+CSV取り込み(予備)で行い、認証情報は預からない。二重計上防止・冪等・鮮度表示 | Accepted (Claude判断・本人未確認) |
| [0017](0017-recurring-payment-source-select.md) | 定期イベントの支払い元は登録済みの銀行口座・カードから選び、カード払い(利用日→引落日)にも対応する | Accepted (Claude判断・本人未確認) |
| [0018](0018-recurring-candidates-and-statement-matching.md) | 定期候補を過去明細から選び、明細表記(別名)で実績と照合して二重計上を防ぐ(固定費のみ。曖昧なら確認待ち) | Accepted (Claude判断・本人未確認) |
| [0019](0019-touch-display-dashboard-and-backlight-control.md) | タッチディスプレイ用ダッシュボードと、夜間のバックライト制御(減光/消灯・タッチ復帰)を分離して作る | Accepted (Claude判断・本人未確認) |
| [0020](0020-setup-scripts-pc-and-server-recovery.md) | セットアップを通常PC用とサーバー復旧用に分け、冪等・dry-run・手作業の明示で整える | Accepted (Claude判断・本人未確認) |
| [0021](0021-category-checkbox-reorder.md) | カテゴリ絞り込みのチェックボックスをハンドルでドラッグ並び替え(Pointer Events・端末ごと保存・チェックと競合しない) | Accepted (Claude判断・本人未確認) |
| [0022](0022-category-clear-all-preset.md) | カテゴリ絞り込みに「すべて解除」プリセットを追加(1カテゴリだけ見る=解除→1つチェック。全解除中は理由を表示) | Accepted (Claude判断・本人未確認) |
