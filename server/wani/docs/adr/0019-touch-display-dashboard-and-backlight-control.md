# 0019. タッチディスプレイ用ダッシュボードと、夜間のバックライト制御を分離して作る

- Status: Accepted (Claude判断・本人未確認。実機確認待ち)
- 日付: 2026-12-12
- 決定者: 本人（dotfiles#17「自宅サーバーのタッチディスプレイにダッシュボードを表示する」）。具体構成は Claude。

## 痕跡の調査結果
- 以前の提案（`server/plan/10_dashboard-voice.md`, 2026-07）は「GUI占有は見送り・方針のみ」で、実装は無かった。Homepage（`:3005`）はサービス一覧でタスク・お金等は出ない。
- キオスク設定・自動起動・表示制御スクリプトは**存在しなかった**（`kiosk`/`backlight`/`systemd --user` の痕跡なし）。
- 実機: HP Pavilion、GNOME(Wayland)・自動ログイン、バックライト `intel_backlight`（root所有）。ブラウザは snap の Firefox のみ（Chromium無し）。**タッチ入力デバイスは現在認識されていない**。

## Decision
1. **ダッシュボード画面**: waniの静的ページ `dashboard.html`（既存APIの読み取りのみ）。白ベース、タスク/お金/睡眠/活動の4タイル、タッチ向け(56px以上の操作部)、60秒ごと自動更新、タイルタッチでPC画面の該当タブへ。
2. **表示制御は別パッケージ** `server/display/`（標準ライブラリのみの `wani_display.py`）。waniやDockerには依存せず、触るのは `/sys/class/backlight/*/{brightness,bl_power}` だけ。
   - 時刻で自動（既定 23:00〜06:30 に減光3%、`night_action=off` で消灯）、朝に**直前の明るさへ復帰**。
   - 手動: `auto/on/dim/off`。タッチで一時復帰（既定180秒、触れている間は延長）。
   - 判定は純粋関数（`desired_state`）、書き込みは冪等。dry-run・`check` あり。
3. **ブラウザ↔制御**: ダッシュボードは `127.0.0.1:8095` の小さなHTTP（loopbackのみ・許可Originのみ書き込み可）を呼ぶ。到達できなければ操作部を隠すだけで表示は続く。減光/消灯中は暗い画面＋「タッチで一時表示」を重ねる（バックライト消灯中のグレア防止。通常画面は白ベース）。
4. **自動起動・復帰**: systemd user の `wani-kiosk.service`（Firefox kiosk、`Restart=always`、waniの起動待ち、プロファイルのクラッシュ復元ダイアログ抑止）と `wani-display.service`。`install.sh` は冪等・`--dry-run` あり、**キオスクの有効化は `--enable-kiosk` を本人が付けたときだけ**。sudoが要る手順（udevルール・videoグループ）は自動実行せず案内のみ。

## Consequences
- 画面を勝手に占有・消灯しない（導入と有効化は本人。テストは偽のsysfsだけを使う）。
- 実機確認が必要: タッチパネルの認識・消灯/復帰・キオスクの全画面・ログイン後の自動起動。
- 本体ディスプレイはGNOMEデスクトップと共用。キオスク有効化後はログインのたびに全画面になる。
