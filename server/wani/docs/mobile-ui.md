# スマホUI 実装メモ

判断の理由は [ADR 0009](adr/0009-mobile-ui-bottom-tabs-keep-legacy-task-app.md)。ここは「何がどこにあるか」だけ。
睡眠・活動の計算とデータの流れは [health-display.md](health-display.md)、金銭は [money-implementation.md](money-implementation.md)。

## 構成
ボトムタブ: **ホーム / タスク / お金 / 健康(睡眠・活動) / 接続**。`?tab=home|tasks|money|health|conn` で直接開ける(`?mode=` があればタスク)。

| 場所 | 役割 |
|---|---|
| `static/index.html` | 既存アプリを `<main id="tasks-app">` として残し、`#m-app`(4ページの器)・`.m-nav`・クイック入力シートを追加 |
| `static/mobile.js` | 新規。タブ切替、ホーム/お金/健康/接続の描画、クイック登録(タスク・お金)、タッチ対応グラフ。表示は `textContent` のみ |
| `static/mobile.css` | 新規。ボトムナビ、カード、シート、フォーム、safe-area、44px のタッチターゲット |
| `static/sw.js` | キャッシュ対象に `mobile.js` / `mobile.css` を追加し、キャッシュ版を `wani-v13` に更新 |
| `tests/test_mobile_ui.py` | 静的構造テスト(既存資産の維持、ナビ、SW 整合、セキュリティ、PWA 設定) |

既存の `app.js` `classic.js` `adventure.js` `map.js` `style.css` `manifest.json` は変更していない(タスクタブは従来どおり)。

## 使う API(新規追加なし)
- ホーム: `GET api/state` / `api/sleep/summary` / `api/activity/summary` / `api/money/conservative` / `api/money/forecast`
- お金: `GET api/money/accounts|conservative|forecast|connections`、`POST api/money/events`・`recurring`(ヘッダ `X-Wani-Actor: mobile-ui`)
- 健康: `GET api/sleep/summary?days=7`、`api/activity/summary?days=7|14|30`
- 接続: `GET api/money/connections`(状態の表示のみ)
- タスク追加: 既存の `POST api/tasks`(従来の「＋」と同じ)

## 画面ごとの要点
- **ホーム**: 昨夜の睡眠(リング・就寝→起床・睡眠負債)、今日のタスク(未完了/進行中/期限切れ、承認済みなら今日やる)、確定支出控除後残高と最低予測残高、今日の歩数・カロリー・距離。クイック入力: ＋タスク / ＋支出 / ＋収入。
- **お金**: 残高 3 指標、予測グラフ(30/60/90 日、定期/計画/収入予定を切替。ドラッグで日付と残高と当日のイベント)、直近 8 件のイベント、口座別の最低予測。
  右上「＋ 登録」: **単発**(種別・内容・金額・口座・日付・状態。カード口座は `card_account_id` で送る)と **毎月(固定額)**(固定額のみ。ADR 0007)。口座とスナップショットの登録は PC のみ。
- **健康**: 睡眠 = 昨夜リング・就寝→起床・睡眠負債・推奨就寝・起床ランク、ステージ時系列(ドラッグで時刻・段階・長さ)、週グラフ(棒タップでその夜に切替)、傾向。
  活動 = 歩数リング・カロリー・距離、日別グラフ 3 種(7/14/30 日、タップで値)、心拍(範囲グラフ)。歩数の出所不明と心拍の受信停止は固定の注意書きで表示。
- **接続**: 接続ごとのカード(状態バッジ・最終同期・再認証・取り込み方法)。Gmail の「Googleでログイン」は無効で、理由を同じカード内に表示。認証情報の入力欄は無い。

## 確認方法と結果(2026-12-11)
- `.venv/bin/python -m pytest -q tests`: 32 件 pass(うちスマホ UI 7 件)。
- 開発用に架空データで別プロセスを起動し(本番 DB・実データには触れない)、Firefox ヘッドレスで幅 320/360/412/768 を確認:
  全タブ(ホーム/タスク/お金/健康・睡眠/健康・活動/接続/登録シート)で **横スクロールなし**、ナビ・ボタン・切替の操作要素に 44px 未満なし。
- ポインタイベントの合成で、予測グラフ・ステージ時系列・棒グラフの吹き出し、登録フォーム(単発・カード・固定額の定期・カード収入の拒否)の送信と監査ログの操作者(`mobile-ui`)を確認。
- 既存のぼうけん / リスト / マップがタスクタブで従来どおり表示されることを確認。
- **未確認**: 実機(Pixel 7a)の PWA/TWA、ダークモード、横向きでのお金/健康画面、iOS Safari。

## 未実装・残課題
- 打刻(何を打刻するかの仕様が未確定。Muse と相談)。
- 口座・スナップショットのスマホ登録、定期イベントの編集・削除、取り込みの確認待ち(`needs_review`)の承認 UI。
- 既存の「＋」「モードタブ」のタッチターゲット拡大(既存資産のため未変更)。
