# 本人作業リスト

本人しかできない作業(認証・実データの入力・本番反映の判断など)。作業の途中で都度聞かず、帰宅後にまとめてやる前提。
終わったらチェックを付ける。判断の背景は [adr/](adr/README.md)。

## A. 本番に反映する(コミット・デプロイ)
2026-12-11 時点の状況: ローカルコミット済み(**push はしていない**)。本番の wani コンテナは、スマホ UI を含む最新の作業ツリーで再ビルド・再起動済み。
- [ ] push するか決める(現状はローカルのみ)。コミットは機能ごとに分けてある(`git log --oneline` 参照: health-receiver / wani お金・睡眠 / 活動 / 睡眠・活動 docs / スマホ UI / スマホ docs)。
- [ ] **コミットしていない既存の変更が残っている**(本リストの作業とは無関係。混ぜていない):
  - `server/wani/src/main.py` の `LLM_MODEL` 既定値の変更(`gemini-2.5-flash-vertex` → `GPT-OSS:20B-ollama-thirdwave`、本人が以前から持つ変更)
  - `server/docker-compose.yml`(litellm・searxng・butler 等)、`server/ai/` `server/litellm/` `server/task-agent/` `server/plan/` `server/.env.example`、`server/searxng/`
- [ ] 動作確認: PC `https://kokko-server-pavilion.tailed0412.ts.net:8443/pc.html`、スマホ(従来の URL。下の G を参照)。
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
- [ ] **活動分の push**: 活動表示はローカルコミット済み(push は A のとおり未実施)
- [ ] **`LLM_MODEL` の未コミット変更**: A のとおり。睡眠・活動・スマホ UI のコミットには含めていない。意図したものか確認し、別コミットにするか決める
- [x] スマホ表示の要否: 本人指示でスマホ UI に実装済み([ADR 0009](adr/0009-mobile-ui-bottom-tabs-keep-legacy-task-app.md))。確認は下の G
- [ ] ADR 0008 の確認(Claude 判断。不満があれば変更): 専用テーブルを持たず read-only で参照する方式でよいか

## G. スマホ UI(実機確認と判断)
背景は [ADR 0009](adr/0009-mobile-ui-bottom-tabs-keep-legacy-task-app.md) と [mobile-ui.md](mobile-ui.md)。
- [ ] **Pixel 7a 実機で確認**: PWA/TWA でホーム→各タブ、予測グラフ・ステージ・棒グラフのドラッグ/タップ、登録シート、ボトムナビの位置(ジェスチャーバーとの干渉)。
  更新が反映されない場合は、アプリを完全に閉じて開き直す(Service Worker のキャッシュ版を `wani-v13` に上げてある)。TWA の APK 再ビルドは不要(同じ URL を開くため)
- [ ] **起動時の画面**: 従来は起動直後にぼうけんが出ていたが、今はホーム。元に戻したい(起動時はタスクタブ)なら指示する(`mobile.js` 末尾の既定タブを変えるだけ)
- [ ] **打刻の仕様**: 何を打刻するか(作業開始/終了・出退勤・服薬など)が未定のため未実装。Muse と相談して決める
- [ ] ダークモード・横向き・iOS での見え方の確認(開発環境では未確認)
- [ ] ADR 0009 の確認(Claude 判断。不満があれば変更): ボトムタブ構成、口座/スナップショットの登録を PC のみにしたこと
- 参考(従来から): 口座・残高スナップショット・定期支出の初期登録は B のとおり PC 画面で行う。Gmail OAuth・認証情報の保存は C のとおり未実装のまま

## H. タスクボード(確認と判断)
背景は [ADR 0010](adr/0010-task-board-ui-wip-limits-and-daily-capacity.md) と [task-board.md](task-board.md)。
- [ ] **実機確認**(PC と Pixel 7a): ドラッグ移動(スマホは長押し→上部の列ゾーンへ)、WIP警告、詳細サイドピーク、クイック追加。長押しの感触(350ms)が合わなければ調整する。スマホは完全に閉じて開き直す(SWキャッシュ `wani-v14`)
- [ ] **「今日の目安」**: 実績(完了のあった日)が3日未満のうちは数値が出ない。出したければ `.env` に `WANI_DAILY_TARGET_DEFAULT=3` のように暫定値を設定(任意)
- [ ] **タスクの大きさ**: 目安は件数ベースでタスクの大きさを考慮しない。見積もり用の項目(S/M/L など)を Project に足すか判断(Project のスキーマ変更。足すなら実装を追加)
- [ ] **スマホの既定**: 「タスク」は新ボードが既定。ぼうけん/リスト/マップは 🎮 ボタンの先。残す/消すを判断
- [ ] 列の意味(waiting=昇格待ち)、上限(ロボコン運営・未分類は無制限)、Review放置7日、期限間近3日が意図どおりか
- [ ] ADR 0010 の確認(Claude 判断。不満があれば変更)
- [ ] ADR 0011 の確認(Claude 判断): 状態変更をドラッグのみにしたため、キーボードだけでは移動できない。詳細に状態変更を足すか判断
- [ ] カウントは「カテゴリ+検索」に連動させた(要対応フィルタには連動しない)。カテゴリのみの連動がよければ指示する
- [ ] **詳細のGitHub情報(ADR 0012)**: private リポジトリのコメント等が出ない場合は、wani の `GITHUB_TOKEN` に該当リポジトリの読み取り権限(Issues/Pull requests/Contents の read)があるか確認。コメント投稿は未実装(要望があれば別途判断。書き込み権限が要る)
- [ ] **スマホの横ボード(ADR 0012)**: 実機で、長押しの感触(350ms)、端での自動スクロール速度(`mobile.js` の `EDGE`/`MAXV`)、列の幅(78vw)が合うか確認。合わなければ指示する
- [ ] Markdownは簡易版(GitHub完全互換ではない)。崩れて困る投稿があれば「GitHubで開く」を使うか、対応を依頼する
- [ ] **レビュー依頼PRの同期(ADR 0013 / dotfiles#7)**: 追加された6件(Go2_deploy #95/#94/#98/#88→Todo、#97/#96→Review、カテゴリ「バイト」)が意図どおりか確認。「未レビューなら依頼がなくてもTodo」「作者のコミット/返信が本人の最新レビュー後ならTodo」の判定でよいか、本人が見なくてよいPRが混ざらないかを判断
- [ ] 対象リポジトリを増やす/変える、同期間隔(既定30分)を変える場合は `docker-compose.yml` の wani の `environment` に `WANI_REVIEW_REPOS=owner/repo,...`・`WANI_REVIEW_SYNC_MINUTES`・`WANI_REVIEW_CATEGORY` を追加して再起動(未設定でも既定値で動く)
- [ ] 本人の手動移動は「判定が変わらない間」だけ尊重される。作者が直す/本人がレビューする等で判定が変わると自動で列が動く挙動でよいか
- [ ] `GITHUB_TOKEN` に他人のprivateリポジトリの読み取り権限が無い場合、そのリポジトリのPRは同期・詳細とも読めない(同期結果にエラー理由が出る)
- [ ] **絞り込み(ADR 0014 / dotfiles#8)**: 初期状態を「バイト以外」にした。**PR同期で入るレビュー依頼PR(カテゴリ バイト)は初期では見えない**(「バイト」にチェック or「すべて」で表示)。この初期値でよいか判断(変えるなら `task-board.js` の `DEFAULT_EXCLUDE`)
- [ ] 絞り込みは端末ごとに保存(PCとスマホは別)。NOTは大文字の `NOT 語` または `-語`。本文・コメントは検索対象外。使い勝手の指示があれば出す

