# 口座連携の受け口(マネーフォワードME同期・CSV取り込み)

Muse 向けの仕様書。設計判断は [ADR 0016](adr/0016-moneyforward-sync-and-csv-import.md)。**認証情報(ID・パスワード・トークン)は wani に送らない・保存しない。**
この文書にも秘密情報は書かない(URLはtailnet内のみ到達可能で、アプリ認証は無い。ADR 0001)。

## 到達URL
**Muse は次を使う(推奨・名前解決も TLS も不要)**: `http://100.95.62.66:8090/api/money/...`
tailnet 内のみ。通信は Tailscale(WireGuard)で暗号化されるため http でよい。公開インターネットには出していない(Funnel 無効、LAN側IPでも待ち受けない)。

| 用途 | URL | 備考 |
|---|---|---|
| **Muse(tailnet端末)** | `http://100.95.62.66:8090/api/money/...` | Tailscale の TCP 転送(`tailscale serve --tcp=8090`)。名前解決不要 |
| tailnet・HTTPS(ホスト名必須) | `https://kokko-server-pavilion.tailed0412.ts.net:8443/api/money/...` | MagicDNS が引けること、**TLSのSNIにホスト名を渡せること**が必要。IP直指定(`https://100.95.62.66:8443`)は TLS エラーになる |
| サーバー本体から | `http://127.0.0.1:8090/api/money/...` | |

`100.95.62.66` はこのサーバー(kokko-server-pavilion)のtailnet IP。変わった場合は `tailscale ip -4` で確認する。
サーバー側設定(リポジトリ外・tailscaled が保持し再起動後も残る): `sudo tailscale serve --bg --tcp=8090 tcp://127.0.0.1:8090`。止めるには `sudo tailscale serve --tcp=8090 off`。

ヘッダー: `Content-Type: application/json` と `X-Wani-Actor: muse`(監査ログの記録者。他のヘッダー・認証は不要)。

## 1. 初回同期の手順(Muse 側)
1. MF(マネーフォワードME)で ゆうちょ銀行・SMBC Olive・EPOSカード の最新の残高と直近の明細を読む。MF側の各口座の「最終更新日時」も控える。
2. **まず `?dry_run=true` で送る**(何も保存されず、作成される口座・件数・除外・失敗だけが返る)。`accounts[].action` が意図どおり(`created`)か、`failures` が空かを確認する。
3. 問題なければ `dry_run` を外して同じ内容を送る。口座(ゆうちょ・Olive・EPOS)は初回に自動作成され、`account_links` で `key` と対応付けられる。
4. 以降は定期(1日1回〜数回)に同じ形式で送る。**再送しても増えない**(冪等)。
5. MF から読めなかった(再認証切れ・取得失敗)ときは、**データを送らず**失敗を報告する(下記)。古い残高を新しい日付で送らない。
6. 初回後、PC/スマホの「接続」画面で口座ごとの同期状態を確認し、カードの**締め日・引落日**と**引落口座**を本人が設定する(未設定のカード利用は引落日が仮置き+確認待ちになる)。

## 2. 残高・明細を送る
`POST /api/money/ingest/moneyforward[?dry_run=true]`

```json
{
  "accounts": [
    {"key": "yucho", "name": "ゆうちょ銀行", "kind": "bank", "source_updated_at": "2026-12-11T08:00:00"},
    {"key": "olive", "name": "SMBC Olive", "kind": "bank", "source_updated_at": "2026-12-11T08:00:00"},
    {"key": "epos",  "name": "EPOSカード", "kind": "card", "closing_day": 4, "payment_day": 27,
     "payment_account_key": "yucho", "source_updated_at": "2026-12-11T08:00:00"}
  ],
  "balances": [
    {"account_key": "yucho", "as_of": "2026-12-11", "amount": 123456}
  ],
  "transactions": [
    {"account_key": "epos",  "date": "2026-12-02", "amount": -2480, "title": "店名", "external_id": "任意の安定ID"},
    {"account_key": "yucho", "date": "2026-12-04", "amount": 50000, "title": "入金の摘要"},
    {"account_key": "yucho", "date": "2026-12-05", "amount": -30000, "title": "カード引落", "type": "card_payment"}
  ],
  "create_missing": true
}
```
(上の金額・店名は書式の例で、実データではない。)

- **`accounts[]`**: `key` は MF 側で安定した任意の識別子(口座番号は使わない)。`kind` は `bank|card|cash|other`。
  `closing_day / payment_day / payment_account_key` は**作成時だけ**使う(既存の口座は上書きしない)。名前が既存の口座と一致すれば作らず対応付ける(`action: linked`)。
  `reauth_required: true` を付けると、その口座の残高は記録せず「再認証が必要そう」と表示する。`source_updated_at` は MF がその口座を最後に更新した時刻。
- **`balances[]`**: `as_of` は**残高が有効な日(MF側の更新日)**で、同期した日ではない。未来日・`source_updated_at` より新しい日付は拒否。カードには残高を送らない。
- **`transactions[]`**:
  - **`amount` は支出・カード利用が負、収入・入金が正**(カードも利用は負)。0は不可。整数円。
  - `type`(任意): `income|expense|transfer|card_payment`。口座間の**振替**と口座側の**カード引落**は `transfer` / `card_payment` を付けると支出として数えない。
    付けない場合、口座側の出金で摘要に「カード」「クレジット」「エポス」「EPOS」(「デビット」は除く)や登録済みカード名を含むものを `card_payment` と推定する。
  - カード口座の**正の金額**(返金・支払い入金)は支出を減らさず、除外(`refund` / `card_payment`)として数える。
  - `external_id`(任意): MFの明細IDがあれば付ける(最も確実な冪等キー)。無ければ「口座・日付・金額・摘要+同一内容の連番」で識別する。
  - `payment_date`(任意): カード利用の引き落とし日が分かる場合。無ければカードの締め日・引落日から計算する。
- 1回の上限は明細5,000件。超える場合は分割して送る。

### レスポンス(200)
```json
{"ok": true, "dry_run": false, "received_at": "2026-12-11T09:00:12",
 "accounts": [{"key": "yucho", "account_id": 3, "name": "ゆうちょ銀行", "kind": "bank", "action": "created"}],
 "snapshots": {"inserted": 1},
 "transactions": {"inserted": 2, "inserted_review": 0, "matched": 0, "duplicate": 0, "failed": 0,
                  "ignored": {"card_payment": 1}, "ignored_total": 1, "samples": []},
 "failures": [], "reauth_required": []}
```
- `snapshots`: `inserted / skipped_same(同日同額は増やさない) / skipped_reauth / failed`。
- `transactions`: `inserted`(新規) / `inserted_review`(同額・近い日付だが店名が違う=**確認待ちとして数える**) / `matched`(別経路=CSV・手入力と同じ取引として統合) /
  `duplicate`(取り込み済み) / `ignored`(カード引落・振替・返金。残高に影響させない) / `failed`(行ごとの理由が `failures[]`)。1行の失敗は他の行を巻き込まない。
- 400: 形式不正、`accounts` に無い口座キー(対応付け済みでもない)、明細が5,000件超。この場合は何も保存されない。

## 3. 同期に失敗したとき(再認証切れなど)
`POST /api/money/sync/moneyforward`
```json
{"ok": false, "error": "MFのゆうちょ再認証が必要", "needs_reauth": true,
 "accounts": [{"key": "yucho", "reauth_required": true}]}
```
最終成功時刻は更新されない。接続画面・お金画面に「再認証が必要そう」「同期が古い(最新として扱えません)」が出る。
同期が成功しているのに MF 側の更新時刻(`source_updated_at`)が48時間以上止まっている口座も「再認証切れの可能性」として警告する。次に正常な同期を送ると解除される。

## 4. 状態の確認
- `GET /api/money/sources` : 口座ごとの残高基準日・同期元・最終同期・取得元の更新・再認証が必要そうか・確認待ち件数・除外件数。
- `GET /api/money/connections` / `GET /api/money/sync` : 接続の状態と最終同期。

## 5. 数え方(二重計上の防止)
- カード利用は**利用日(committed)**で確定支出に数え、実際の引き落とし日(cashflow)に引落口座から出る。口座側の「カード引落」は同じお金なので**数えない**。
- 残高スナップショットが基準。基準日以前の明細は残高に反映済みとして数えない(ADR 0004)。
- 別経路の同一取引(MF と CSV)は、同口座・同額・同日なら店名が違っても1件に統合。近い日(±3日)で店名一致も統合。同じ経路の別行は統合しない(同日に同額を2回買った場合を潰さない)。

## 6. CSV 取り込み(画面)
PC・スマホの「接続」画面の下部。API: `GET /api/money/csv/profiles`、`POST /api/money/csv/preview`、`POST /api/money/csv/import`
(本文は `content_b64`(CSVのbase64)、`profile`、`account_id` または `new_account`、上書き用に `encoding / delimiter / header_row / mapping / invert_sign`)。
プレビューは取り込みを実際に流して rollback し、件数・期間・合計・重複候補を返す。**ゆうちょ・エポス・Olive のプリセットは実CSVでの確認が無い(`verified:false`)。**
