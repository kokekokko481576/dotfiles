# 本人作業リスト

本人しかできない作業(認証・実データの入力・本番反映の判断など)。作業の途中で都度聞かず、帰宅後にまとめてやる前提。
終わったらチェックを付ける。判断の背景は [adr/](adr/README.md)。

## A. 本番に反映する(コミット・デプロイ)
2026-12-11 時点の状況: 本人の指示で 2 コミット作成済み(`cb5e6e4` health-receiver、`edebb2f` wani のお金・睡眠・接続一覧)。**push はしていない**。
本番の wani コンテナは、活動タブまでを含む最新の作業ツリーでビルド・起動済み(本人の指示による)。
- [ ] 未コミット分を確認してコミットする(活動表示と今回のドキュメント):
  - 活動: `src/activity_api.py` `tests/test_activity.py` `static/pc.css` `pc.html` `pc.js`、`src/main.py` の活動ルーター登録(import と `include_router`)
  - ドキュメント: `docs/adr/0008-*.md` `docs/adr/README.md` `docs/health-display.md` `docs/user-actions.md` `docs/money-implementation.md` `README.md`
  - `server/docker-compose.yml` と `server/wani/src/main.py` には、本リストの作業と無関係な未コミット差分(litellm・searxng 等、`LLM_MODEL`)が混ざっている。**混ぜずに `git add -p` で分ける**
- [ ] push するか決める(現状はローカルのみ)。
- [ ] 動作確認: `https://kokko-server-pavilion.tailed0412.ts.net:8443/pc.html`(PC。タスク/お金/睡眠/活動/接続)と、スマホ UI(従来の URL)が従来どおり動くこと。
- 初回起動で `/mnt/data/ai/wani/wani.db` は作成済み(コンテナは現状 root 実行)。

## B. 実データを入れる(本人だけが知っている情報)
実残高・口座情報は Claude もリポジトリも持たない。PC 画面の「登録」(または API)から入れる。
- [ ] 対象口座(ゆうちょ銀行・SMBC Olive・EPOS カード)を登録する(「最低限残したい金額」は任意。不要なら0円のまま)
- [ ] 各口座の**残高スナップショット**を登録(最新日付で。ADR 0004)
- [ ] カードごとの**締め日・引き落とし日・引き落とし口座**を登録
- [ ] **定期支出一覧**を登録する。登録できるのは**固定額のものだけ**(家賃など)。金額が変わるものは計画支出で個別に
- [ ] **収入予定**(仕送り・給料)を入金日つきで登録し、確実か見込みかを決める
- [ ] 要件の未確定事項に回答: [money-requirements.md §8](money-requirements.md)(「確実な収入」の線引きなど)

## C. 自動取り込みの準備(認証・権限が必要なもの)
方針は [ADR 0006](adr/0006-no-credential-scraping-use-notices-csv-manual-muse.md): 認証情報を預かるスクレイピングはしない。
通知メール・CSV・手動・Muse経由の組み合わせ。PC 画面の「接続」で状態を確認できる(ログインボタンは無効のまま)。
- [ ] **Gmail(購入・利用通知メール)を使うか決める**。使う場合は、OAuth の保存方法(保存先・暗号化・失効)と Google の同意画面・読み取り専用スコープの設定を決めてから、
  ログインボタンを実装する(本人の認証操作が必要。保存方法を決める前は実装しない)
- [ ] 銀行・カードの通知メールが Gmail に届くか、CSV を出せるかを確認する(ゆうちょ・SMBC Olive・EPOS)
- [ ] Muse に取り込みを任せる範囲を決める(Muse は `POST /api/money/events/import` と `/sync/muse_sync` を使う。`X-Wani-Actor: muse`)
- [ ] マネーフォワードME は今回使わない方針(無料枠 3 件・有料版に入らない・認証更新を避けたい)。使う場合は別途判断
  ([ADR 0003](adr/0003-account-money-first-no-moneyforward-dependency.md))
- [ ] 購入履歴メール(Amazon・マルツ・AliExpress)・ポイント管理に進む場合の対象と権限(拡張、今回は未着手)

## D. Phase 0 の残り(本番に影響するため本人の承認が必要)
- [ ] `wani.db` のバックアップ: `/mnt/data/ai` は restic の対象だが、稼働中の SQLite(WAL)をそのままコピーすると不整合になり得る。
  `scripts/backup.sh` に `sqlite3 wani.db ".backup ..."` を足すか判断する
- [ ] wani コンテナの非 root 化(`/mnt/data/ai/wani` の所有者変更を伴う)
- [ ] tailnet の参加端末と ACL の確認 / GitHub PAT の権限範囲の確認
- [ ] `daily_plan/` 履歴が 2026-08-04 で止まっている原因の確認 / Google ToDo の役割の決定
- [ ] issue #4 のチェックリスト(Phase 0/1)を、上記の結果に合わせて更新

## E. 確認してほしい Claude の判断(不満があれば変更する)
- [ ] [ADR 0004](adr/0004-snapshot-is-the-balance-baseline.md) スナップショット基準 / [ADR 0005](adr/0005-import-dedup-keep-and-count-uncertain.md) 取り込み重複の扱い
- [ ] 確認待ち(`needs_review`)の重複候補は「数える」にした(保守側)
- [ ] 定期イベントの置き換えは、確定(committed/settled)イベントだけが予測を置き換える。`planned` は置き換えない

## F. 睡眠・活動表示まわり(判断・調査が必要)
背景は [ADR 0008](adr/0008-health-data-read-only-from-health-receiver-sqlite.md) と [health-display.md](health-display.md)。
- [ ] **歩数の出所問題**: 歩数・距離・活動カロリーは `data_origin` が付かない日別合計で、バンドを着けていない日(出張の 12/7〜9)にも歩数が出る
  (スマホの歩数が混ざっている可能性)。「バンドの歩数だけ」にしたいか決める。そうする場合は HC Webhook の送信設定(送信元の絞り込み・生レコード送信)を確認する
- [ ] **心拍の受信停止の調査**: Mi Fitness 由来の心拍が 2026-11-27 06:34 で止まっている。Mi Fitness の Health Connect 書き込み許可(心拍)、
  HC Webhook の送信対象に心拍が入っているか、を確認する。SpO2・HRV・運動セッションも未受信(同じ確認で一緒に見る)
- [ ] **歩数の目安**: 歩数リングの 8,000 歩は仮の値(`src/activity_api.py` の `STEP_GOAL`)。変えたい値を決める
- [ ] **活動分のコミット/push**: 上記 A のとおり。活動表示(`activity_api.py` ほか)は未コミット
- [ ] **`LLM_MODEL` の未コミット変更**: `src/main.py` の既定値(`gemini-2.5-flash-vertex` → `GPT-OSS:20B-ollama-thirdwave`)は本人が以前から持つ変更で、
  睡眠・活動のコミットには含めていない。意図したものか確認し、別コミットにするか決める
- [ ] **スマホ表示の要否**: 睡眠・活動をスマホ UI(`index.html`)に出すか決める(案: ホームに昨夜の睡眠を1行)。現状は PC 画面のみ
- [ ] ADR 0008 の確認(Claude 判断。不満があれば変更): 専用テーブルを持たず read-only で参照する方式でよいか

