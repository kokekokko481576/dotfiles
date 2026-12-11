"""金銭API(/api/money/*)。仕様は docs/money-requirements.md、設計判断は docs/decision-log.md。
アプリ認証は無い(tailnet内のみ公開)ため、書き込みは X-Wani-Actor を audit_log に残す。"""
from datetime import date, timedelta
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field

import db
import money
import money_repo as repo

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
    account_id: int
    day_of_month: int = Field(ge=1, le=31)
    start_date: date
    end_date: Optional[date] = None


class RecurringPatch(BaseModel):
    title: Optional[str] = None
    amount: Optional[int] = Field(default=None, gt=0)
    amount_is_estimate: Optional[bool] = None  # True は拒否(固定額のみ)
    day_of_month: Optional[int] = Field(default=None, ge=1, le=31)
    end_date: Optional[date] = None
    active: Optional[bool] = None


class ConnectionPatch(BaseModel):
    """接続の状態だけを更新する。認証情報(トークン・パスワード等)はここでも保存しない。"""
    status: Optional[Literal["not_configured", "connected", "needs_reauth", "error", "disabled"]] = None
    needs_reauth: Optional[bool] = None
    note: Optional[str] = Field(default=None, max_length=200)  # 自由メモ。パスワード等は書かない


class SyncIn(BaseModel):
    ok: bool
    error: Optional[str] = None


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


@router.post("/events/import")
def import_event(body: ImportIn, conn=Depends(get_conn), who: str = Depends(actor)):
    d = body.model_dump(exclude={"source", "source_id"})
    return _call(repo.import_event, conn, who, body.source, body.source_id, d)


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
    return repo.record_sync(conn, who, source, body.ok, body.error)


@router.get("/audit")
def audit(limit: int = Query(100, ge=1, le=500), conn=Depends(get_conn)):
    return {"audit": repo.list_audit(conn, limit)}
