# タスクボード 実装メモ

設計判断は [ADR 0010](adr/0010-task-board-ui-wip-limits-and-daily-capacity.md)。

## 構成
- `src/task_rules.py`: 列・上限・放置日数・目安の計算(純関数)。
- `src/github_tasks.py`: カテゴリ/期限/更新日の取得、`create_task`(category/status/due)、`update_category`、`done_dates`。
- `src/main.py`: `/api/state`(+`categories`,`rules`)、`POST /api/tasks`、`POST /api/tasks/{id}/status`(`check_wip`,`force`)、`POST /api/tasks/{id}/category`、`GET /api/capacity`。
- `static/task-board.js`: PC/スマホ共通ロジック(`window.WaniTasks`)。`pc.js`(ボード)、`mobile.js`(`m-tasks`)。

## API 要点
- 状態変更 `{status, check_wip:true, force:false}`: 上限超過なら 409 `{code:"wip_limit", category, limit, current, message}`。`force:true` で実行。`check_wip` なしは従来どおり。
- `GET /api/capacity`: `target`/`done_today`/`remaining`/`hints`/`sleep`/`method`/`caveat`。実績不足なら `target:null`。

## 確認結果(開発環境・モックデータと実データ読み取り)
- テスト: `python -m pytest tests` 49件。node があれば `task-board.js` の純関数も検証。
- PC 1400px: 6列が横並び、横スクロールなし。WIP警告ダイアログ、昇格・ドラッグ・追加・絞り込み・検索を操作確認。
- スマホ 360/412px: 横スクロールなし、全ボタン44px以上(自動計測で小さいターゲット0件)、WIP警告シート、🎮との往復を確認。
- 実データ(Project #48, 40件)は読み取り専用でレイアウト確認のみ(書き込み操作は未実施)。

## 残課題
- 実機(Pixel 7a)確認、タスクの大きさの扱い、実績が溜まるまで目安が出ない点([user-actions.md](user-actions.md) H)。
