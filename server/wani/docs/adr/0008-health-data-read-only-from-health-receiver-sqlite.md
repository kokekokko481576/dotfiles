# 0008. 睡眠・活動は health-receiver の SQLite を正とし、wani は読み取り専用で参照する(専用テーブルは持たない)

- Status: Accepted (Claude判断・本人未確認。「睡眠・活動を wani に出す」ことは本人の指示、実装方式は Claude)
- 日付: 2026-12-11
- 決定者: 本人(睡眠・活動を wani に表示する指示)。データの持ち方・障害時の方針は Claude

## Context
- Xiaomi Smart Band 8 → Mi Fitness → Health Connect → HC Webhook → `health-receiver`(別コンテナ)→ SQLite、という経路が既にある。
  正は `raw_events`(受信した JSON をそのまま保存。SHA256 で重複排除)で、正規化テーブルは作り直せる。
- 睡眠の集計・助言(`health-receiver/bin/`)は既に実装・検証済みで、ここが「睡眠の定義」(Mi Fitness のみ対象、仮眠除外、起床日基準など)を持つ。
- wani に睡眠・活動を表示したい。wani 側に写しを作ると、二重管理・同期ずれ・集計定義の二重実装が起きる。
- health-receiver の DB は WAL モード。書き込みは receiver だけが行う。

## Decision
1. **正は health-receiver の SQLite(`raw_events`)のまま**。wani は取り込み・複製をしない。
2. wani コンテナには、DB ディレクトリ(`/mnt/data/ai/health-receiver` → `/health:ro`)と集計ロジック(`health-receiver/bin` → `/app/health_bin:ro`)を
   **読み取り専用でマウント**する。接続は `mode=ro`。wani から receiver の DB・助言の状態ファイルへ書き込まない
   (`sleep_advice.build(save=False)`)。
3. 表示は**読み取り専用の API**で行う: `GET /api/sleep/summary`、`GET /api/activity/summary`。
   睡眠の集計は `bin/` の関数を再利用し、wani 側で再実装しない。時系列(ステージの区間)が必要になったため
   `bin/` に `stage_segments` を足した(既存の集計結果は変えない)。
4. **wani に専用テーブルを作らない**(`wani.db` に睡眠・活動のテーブルを足さない)。理由: 正が二つになる、再送・更新の
   重複排除をやり直すことになる、バックアップ対象が増える、読み取り時に集計しても件数が小さく(数十〜数百行)性能問題がない。
5. **障害時に他機能を止めない**: マウント欠如・DB 破損・パースエラーなどでは、API は例外を送出せず
   `{"available": false, "reason": <例外の型名>}` を返し(詳細は返さない)、画面は「読めません」と表示する。
   タスク・お金・接続の機能には影響しない。wani の起動も health-receiver に依存しない(`depends_on` を付けない)。

## Consequences
- データの定義(睡眠の対象機器・仮眠・日付の帰属)が一か所にある。助言ロジックを変えれば表示も変わる。
- wani のコンテナは health-receiver のディレクトリ構成(`health_connect.sqlite`、`bin/`)に依存する。パスは環境変数
  (`HEALTH_DATA_DIR`、`HEALTH_BIN_DIR`)で変えられる。
- 読み取りのたびに `raw_events` を走査する。件数が大きく増えたら、キャッシュか集計テーブルを新しい ADR で検討する。
- read-only マウントでも WAL の DB を読めることは本番で確認済み(receiver が `-wal`/`-shm` を保持しているため)。receiver を止めた状態でも読めるかは未確認。
- 活動(歩数・活動カロリー・距離)は書き出しアプリが日別合計として送る。**`data_origin` が付かず出所が不明**で、バンドを着けていない日にも
  歩数が出る(スマホの歩数が混ざる可能性)。表示には注記を出している。心拍は Mi Fitness 由来のみで、現状は 11/27 で受信が止まっている。
  どちらも本人の判断・調査が必要([user-actions.md](../user-actions.md) の F)。
- 睡眠・活動は本人の健康情報。wani はアプリ認証なし(tailnet 内のみ)なので、公開範囲を広げるときは認証と合わせて見直す。
