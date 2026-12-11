# 本人作業リスト

本人しかできない作業(認証・実データの入力・本番反映の判断など)。作業の途中で都度聞かず、帰宅後にまとめてやる前提。
終わったらチェックを付ける。判断の背景は [adr/](adr/README.md)。

## A. 本番に反映する(コミット・デプロイ)
- [ ] 未コミット差分を確認してコミット/push する(Claude はコミットしていない)。
  - `server/wani/src/main.py` には 2 種類の差分が混ざっている: 以前からの `LLM_MODEL` 既定値の変更(1 行、意図したものか要確認)と、
    今回の金銭ルーター登録(import と `include_router` の 2 か所)。コミット時に分けるなら `git add -p`。
  - 新規: `src/db.py` `money*.py` `static/pc.*` `tests/` `requirements-dev.txt` `docs/` `README.md`
- [ ] 本番反映(Claude は再起動・デプロイをしていない): `cd ~/dotfiles/server && docker compose build wani && docker compose up -d wani`
  - 初回起動で `/mnt/data/ai/wani/wani.db` が作られる(コンテナは現状 root 実行)。
- [ ] 動作確認: `https://kokko-server-pavilion.tailed0412.ts.net:8443/pc.html`(PC)と、スマホ UI(従来の URL)が従来どおり動くこと。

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
