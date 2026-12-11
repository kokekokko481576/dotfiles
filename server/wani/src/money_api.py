"""金銭API(/api/money/*)。仕様は docs/money-requirements.md、設計判断は docs/decision-log.md。
アプリ認証は無い(tailnet内のみ公開)ため、書き込みは X-Wani-Actor を audit_log に残す。"""
from datetime import date, datetime, timedelta
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field

import csv_import
import db
import money
import money_ingest
import money_repo as repo
import recurring_match

router = APIRouter(prefix="/api/money", tags=["money"])
MAX_FORECAST_DAYS = 400


def get_conn():
    conn = db.connect()
    try:
        yield conn
    finally:
        conn.close()


def actor(x_wani_actor: str = Header(default="api")) -> str:
    return x_wani_actor[:40]


def _call(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except repo.RepoError as e:
        status = {"not_found": 404, "conflict": 409}.get(e.code, 400)
        raise HTTPException(status_code=status, detail=str(e))


class AccountIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    kind: Literal["bank", "cash", "other", "card"]
    safety_level: int = Field(default=0, ge=0)  # 任意。口座に最低限残したい金額(初期値0円)
    closing_day: Optional[int] = Field(default=None, ge=1, le=31)
    payment_day: Optional[int] = Field(default=None, ge=1, le=31)
    payment_month_offset: int = Field(default=1, ge=0, le=3)
    payment_account_id: Optional[int] = None


class SnapshotIn(BaseModel):
    account_id: int
    as_of: date
    amount: int


class EventIn(BaseModel):
    kind: Literal["income", "expense", "transfer", "reimbursement"]
    status: Literal["planned", "committed", "settled"] = "committed"
    title: str = Field(min_length=1, max_length=120)
    amount: int = Field(gt=0)
    account_id: Optional[int] = None
    from_account_id: Optional[int] = None
    to_account_id: Optional[int] = None
    card_account_id: Optional[int] = None
    committed_at: Optional[date] = None
    cashflow_at: Optional[date] = None
    recurring_id: Optional[int] = None
    recurring_period: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}$")


class EventPatch(BaseModel):
    status: Optional[Literal["planned", "committed", "settled", "cancelled"]] = None
    title: Optional[str] = Field(default=None, min_length=1, max_length=120)
    amount: Optional[int] = Field(default=None, gt=0)
    cashflow_at: Optional[date] = None
    committed_at: Optional[date] = None
    recurring_id: Optional[int] = None
    recurring_period: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}$")
    needs_review: Optional[bool] = None
    review_note: Optional[str] = None


class ImportIn(EventIn):
    source: str = Field(min_length=1, max_length=40)
    source_id: str = Field(min_length=1, max_length=200)


class RecurringIn(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    kind: Literal["income", "expense"]
    # 固定額のみ登録可。fixed 以外・見込み値は理由つきの400で拒否する(422ではなく説明を返すため型は緩くしている)
    cost_class: Literal["fixed", "semi_fixed", "variable"] = "fixed"
    amount: int = Field(gt=0)
    amount_is_estimate: bool = False
    aliases: list[str] = Field(default_factory=list, max_length=10)  # 明細表記(照合用の別名)。表示名(title)とは別に持つ
    account_id: Optional[int] = None       # 支払い元(銀行口座など)。カードを選んだ場合も account_id か card_account_id にそのIDを入れる
    card_account_id: Optional[int] = None  # カード払い: 発生日=利用日。カードの締め日・引落日で引き落とし日を計算する
    day_of_month: int = Field(ge=1, le=31)
    start_date: date
    end_date: Optional[date] = None


class RecurringPatch(BaseModel):
    title: Optional[str] = None
    amount: Optional[int] = Field(default=None, gt=0)
    aliases: Optional[list[str]] = Field(default=None, max_length=10)  # 明細表記(照合用の別名)
    amount_is_estimate: Optional[bool] = None  # True は拒否(固定額のみ)
    day_of_month: Optional[int] = Field(default=None, ge=1, le=31)
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    active: Optional[bool] = None
    account_id: Optional[int] = None       # 支払い元の変更(カードもIDで指定可)
    card_account_id: Optional[int] = None


class ConnectionPatch(BaseModel):
    """接続の状態だけを更新する。認証情報(トークン・パスワード等)はここでも保存しない。"""
    status: Optional[Literal["not_configured", "connected", "needs_reauth", "error", "disabled"]] = None
    needs_reauth: Optional[bool] = None
    note: Optional[str] = Field(default=None, max_length=200)  # 自由メモ。パスワード等は書かない


class SyncAccountIn(BaseModel):
    key: str = Field(min_length=1, max_length=40)
    reauth_required: bool = False
    error: Optional[str] = Field(default=None, max_length=200)


class SyncIn(BaseModel):
    ok: bool
    error: Optional[str] = None
    needs_reauth: bool = False                       # 再認証が必要そう(失敗時)
    accounts: list[SyncAccountIn] = []               # 口座ごとの状態(任意)


class AcctSpec(BaseModel):
    """取得元の口座。key は取得元側の安定した識別子(例 yucho)。口座番号など秘密値は送らない。"""
    key: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=60)
    kind: Literal["bank", "card", "cash", "other"]
    closing_day: Optional[int] = Field(default=None, ge=1, le=31)         # 作成時だけ使う(既存は上書きしない)
    payment_day: Optional[int] = Field(default=None, ge=1, le=31)
    payment_account_key: Optional[str] = None                             # カードの引落口座(accounts内のkey)
    reauth_required: bool = False
    source_updated_at: Optional[datetime] = None                          # 取得元がその口座を最後に更新した時刻


class BalanceIn(BaseModel):
    account_key: str
    as_of: date
    amount: int


class TxnIn(BaseModel):
    account_key: str
    date: date
    amount: int = Field(description="支出・カード利用は負、収入・入金は正")
    title: str = Field(default="", max_length=200)
    type: Optional[Literal["income", "expense", "transfer", "card_payment"]] = None
    external_id: Optional[str] = Field(default=None, max_length=120)
    payment_date: Optional[date] = None                                   # カード利用の引き落とし日(分かる場合)


class MfIngestIn(BaseModel):
    accounts: list[AcctSpec] = []
    balances: list[BalanceIn] = []
    transactions: list[TxnIn] = Field(default_factory=list, max_length=money_ingest.MAX_TXNS)
    create_missing: bool = True


class CsvIn(BaseModel):
    filename: Optional[str] = Field(default=None, max_length=200)
    content_b64: str
    profile: Optional[str] = None
    account_id: Optional[int] = None
    new_account: Optional[dict] = None
    encoding: Optional[Literal["utf-8-sig", "cp932"]] = None
    delimiter: Optional[Literal[",", "\t", ";"]] = None
    header_row: Optional[int] = Field(default=None, ge=-1, le=50)
    mapping: Optional[dict] = None
    invert_sign: Optional[bool] = None


# ---- 口座・残高
@router.get("/accounts")
def accounts(conn=Depends(get_conn)):
    return {"accounts": repo.list_accounts(conn)}


@router.post("/accounts", status_code=201)
def post_account(body: AccountIn, conn=Depends(get_conn), who: str = Depends(actor)):
    return _call(repo.create_account, conn, who, body.model_dump())


@router.post("/snapshots", status_code=201)
def post_snapshot(body: SnapshotIn, conn=Depends(get_conn), who: str = Depends(actor)):
    return _call(repo.add_snapshot, conn, who, body.account_id, body.as_of, body.amount)


@router.get("/balances")
def balances(conn=Depends(get_conn)):
    base = money.base_state(repo.list_accounts(conn), repo.list_snapshots(conn))
    return {"balances": [{"account_id": k, "name": v["name"], "amount": v["amount"],
                          "as_of": v["as_of"].isoformat() if v["as_of"] else None,
                          "safety_level": v["safety_level"]} for k, v in base.items()]}


# ---- イベント
@router.get("/events")
def events(status: Optional[str] = None, date_from: Optional[date] = None,
           date_to: Optional[date] = None, conn=Depends(get_conn)):
    return {"events": repo.list_events(conn, status, date_from, date_to)}


@router.post("/events", status_code=201)
def post_event(body: EventIn, conn=Depends(get_conn), who: str = Depends(actor)):
    return _call(repo.create_event, conn, who, body.model_dump())


@router.patch("/events/{event_id}")
def patch_event(event_id: int, body: EventPatch, conn=Depends(get_conn), who: str = Depends(actor)):
    return _call(repo.update_event, conn, who, event_id, body.model_dump(exclude_unset=True))


class ResolveIn(BaseModel):
    recurring_id: Optional[int] = None  # 選んだ定期の実績にする。null=別物として確認待ちを外す


@router.get("/recurring/candidates")
def recurring_candidates(sort: str = "count", conn=Depends(get_conn)):
    """過去明細から定期候補(同じ支払い元・同じ金額・似た店名で別の月に2回以上)。sort=count(回数順)|next(次回発生日が近い順)。全件返す。"""
    if sort not in ("count", "next"):
        raise HTTPException(422, "sort は count か next です")
    return {"candidates": recurring_match.candidates(conn, sort)}


@router.get("/recurring/statements")
def recurring_statements(q: str = "", kind: Optional[str] = None, limit: int = 30, conn=Depends(get_conn)):
    """別名の選択用に過去明細を検索(1回だけの明細も対象。定期に紐づいていない実績のみ)。"""
    return {"statements": recurring_match.statements(conn, q, kind, limit)}


@router.get("/recurring/reviews")
def recurring_reviews(conn=Depends(get_conn)):
    """定期との照合が曖昧で確認待ちの明細(候補の定期つき)。"""
    return {"reviews": recurring_match.reviews(conn)}


@router.post("/events/{event_id}/resolve-recurring")
def resolve_recurring(event_id: int, body: ResolveIn, conn=Depends(get_conn), who: str = Depends(actor)):
    return _call(recurring_match.resolve, conn, who, event_id, body.recurring_id)


@router.post("/events/import")
def import_event(body: ImportIn, conn=Depends(get_conn), who: str = Depends(actor)):
    d = body.model_dump(exclude={"source", "source_id"})
    res = _call(repo.import_event, conn, who, body.source, body.source_id, d)
    if res.get("result") in ("inserted", "inserted_review"):  # 定期の予測を実績に置き換える(曖昧なら確認待ち)
        res["recurring"] = _call(recurring_match.match_event, conn, who, res["event_id"], True)["result"]
    return res


# ---- 定期イベント
@router.get("/recurring")
def recurring(conn=Depends(get_conn)):
    return {"recurring": repo.list_recurring(conn)}


@router.post("/recurring", status_code=201)
def post_recurring(body: RecurringIn, conn=Depends(get_conn), who: str = Depends(actor)):
    return _call(repo.create_recurring, conn, who, body.model_dump())


@router.patch("/recurring/{rec_id}")
def patch_recurring(rec_id: int, body: RecurringPatch, conn=Depends(get_conn), who: str = Depends(actor)):
    return _call(repo.update_recurring, conn, who, rec_id, body.model_dump(exclude_unset=True))


# ---- 指標
@router.get("/conservative")
def conservative(today: Optional[date] = None, conn=Depends(get_conn)):
    """確定支出控除後残高(保守的指標)。将来収入・定期イベント・計画支出は含めない。"""
    return money.conservative_balance(repo.list_accounts(conn), repo.list_snapshots(conn),
                                      repo.list_events(conn), today or date.today())


@router.get("/forecast")
def forecast(start: Optional[date] = None, end: Optional[date] = None, days: int = Query(90, ge=1, le=MAX_FORECAST_DAYS),
             include_income: bool = True, include_recurring: bool = True,
             include_planned: bool = True, include_reimbursement: bool = False, conn=Depends(get_conn)):
    """日付別予測残高。含め方は4つのフラグで切り替える。最低残高とその日付、口座別の安全水準割れを返す。"""
    s = start or date.today()
    e = end or s + timedelta(days=days)
    if e < s or (e - s).days > MAX_FORECAST_DAYS:
        raise HTTPException(status_code=400, detail=f"期間は0〜{MAX_FORECAST_DAYS}日にしてください")
    opts = money.ForecastOptions(include_income, include_recurring, include_planned, include_reimbursement)
    return money.forecast(repo.list_accounts(conn), repo.list_snapshots(conn), repo.list_events(conn),
                          repo.list_recurring(conn), s, e, opts)


# ---- 接続一覧(状態の確認だけ。実際の外部認証・認証情報の保存は未実装: ADR 0006)
@router.get("/connections")
def connections(conn=Depends(get_conn)):
    return {"connections": repo.connections_view(conn)}


@router.patch("/connections/{key}")
def patch_connection(key: str, body: ConnectionPatch, conn=Depends(get_conn), who: str = Depends(actor)):
    return _call(repo.update_connection, conn, who, key, body.model_dump(exclude_unset=True))


# ---- 同期状態・監査
@router.get("/sync")
def sync(conn=Depends(get_conn)):
    return {"sources": repo.sync_view(conn)}


@router.post("/sync/{source}")
def post_sync(source: str, body: SyncIn, conn=Depends(get_conn), who: str = Depends(actor)):
    if body.ok:
        return repo.record_sync(conn, who, source, True, body.error)
    # 失敗: 最終成功時刻は変えない(古いデータを最新として扱わない)。再認証が必要そうなら接続に反映
    return money_ingest.record_failure(conn, who, source, body.error, body.needs_reauth,
                                       [a.model_dump() for a in body.accounts])


@router.get("/audit")
def audit(limit: int = Query(100, ge=1, le=500), conn=Depends(get_conn)):
    return {"audit": repo.list_audit(conn, limit)}


# ---- 口座連携: マネーフォワードME同期の受け口(Museが送る)・口座別の同期状態・CSV取り込み(ADR 0016)
@router.post("/ingest/moneyforward")
def ingest_moneyforward(body: MfIngestIn, dry_run: bool = False, conn=Depends(get_conn), who: str = Depends(actor)):
    """残高・明細を冪等に取り込む。dry_run=true なら件数だけ返して保存しない。形式は docs/money-sync.md。"""
    return _call(money_ingest.ingest_moneyforward, conn, who, body.model_dump(mode="python"), dry_run)


@router.get("/sources")
def sources(conn=Depends(get_conn)):
    return money_ingest.sources_view(conn)


@router.get("/csv/profiles")
def csv_profiles():
    return {"profiles": csv_import.public_profiles(), "max_bytes": csv_import.MAX_BYTES}


def _csv(conn, who, body: CsvIn, commit: bool):
    try:
        return csv_import.run(conn, who, body.model_dump(), commit)
    except csv_import.CsvError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except repo.RepoError as e:
        raise HTTPException(status_code={"not_found": 404, "conflict": 409}.get(e.code, 400), detail=str(e))


@router.post("/csv/preview")
def csv_preview(body: CsvIn, conn=Depends(get_conn), who: str = Depends(actor)):
    return _csv(conn, who, body, False)


@router.post("/csv/import")
def csv_do_import(body: CsvIn, conn=Depends(get_conn), who: str = Depends(actor)):
    return _csv(conn, who, body, True)
