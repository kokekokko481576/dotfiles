"""明細CSVの解析(文字コード・区切り・ヘッダー行・列対応の検出)とプレビュー/取り込み。ADR 0016。

重要: ゆうちょダイレクト・EPOS・SMBC Olive の**実CSVサンプルはまだ手元に無い**。プリセット(profiles)は
一般的な列名の候補を並べただけで、`verified: False`(実CSVでの確認なし)。列対応は必ずプレビューで確認し、
合わなければ手動で列を選ぶ(mapping)。未確認の形式を「対応済み」とは扱わない。
"""
import base64
import csv
import io
import re
import unicodedata
from datetime import date, datetime

import money
import money_ingest as ing
import money_repo as repo

MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 20000
ENCODINGS = ("utf-8-sig", "cp932")
DELIMS = (",", "\t", ";")
FIELDS = ("date", "title", "amount", "deposit", "withdrawal", "balance")
FIELD_LABEL = {"date": "日付", "title": "摘要・店名", "amount": "金額(1列)", "deposit": "入金(受入)",
               "withdrawal": "出金(払出)", "balance": "残高(任意)"}

PROFILES = {
    "yucho": {"label": "ゆうちょダイレクト(入出金明細)", "kind": "bank", "verified": False,
              "date": ["取扱日", "お取扱日", "取引日", "日付", "年月日"], "title": ["摘要", "取引内容", "お取り扱い内容", "内容", "備考"],
              "deposit": ["受入金額", "入金金額", "お預入金額", "お預り金額", "入金額", "入金"],
              "withdrawal": ["払出金額", "出金金額", "お支払金額", "お引出金額", "出金額", "出金"],
              "balance": ["残高", "差引残高", "現在高"], "amount": []},
    "epos": {"label": "エポスカード(ご利用明細)", "kind": "card", "verified": False,
             "date": ["ご利用日", "利用日", "年月日", "日付"], "title": ["ご利用箇所", "ご利用店名", "利用店名", "利用先", "ご利用内容", "摘要"],
             "amount": ["ご利用金額", "利用金額", "お支払金額", "支払金額", "金額"], "deposit": [], "withdrawal": [], "balance": []},
    "smbc_olive": {"label": "SMBC Olive / 三井住友カード(ご利用明細)", "kind": "card", "verified": False,
                   "date": ["ご利用日", "利用日", "日付", "年月日"], "title": ["ご利用先など", "ご利用店名", "利用店名", "ご利用内容", "摘要", "利用先"],
                   "amount": ["ご利用金額", "利用金額", "お支払い金額", "支払金額", "金額"], "deposit": [], "withdrawal": [], "balance": []},
    "generic": {"label": "汎用(列を自分で選ぶ)", "kind": None, "verified": False,
                "date": ["日付", "取引日", "利用日", "年月日"], "title": ["摘要", "内容", "店名", "利用先"],
                "amount": ["金額"], "deposit": ["入金", "受入"], "withdrawal": ["出金", "払出"], "balance": ["残高"]},
}


def public_profiles() -> list[dict]:
    return [{"key": k, "label": v["label"], "kind": v["kind"], "verified": v["verified"]} for k, v in PROFILES.items()]


class CsvError(ValueError):
    pass


# ---------------------------------------------------------------- 低レベル

def decode(raw: bytes, encoding: str | None = None) -> tuple[str, str]:
    if len(raw) > MAX_BYTES:
        raise CsvError(f"ファイルが大きすぎます({MAX_BYTES // 1024 // 1024}MBまで)")
    if not raw.strip():
        raise CsvError("空のファイルです")
    for enc in ([encoding] if encoding else ENCODINGS):
        try:
            return raw.decode(enc), ("utf-8" if enc == "utf-8-sig" else enc)
        except (UnicodeDecodeError, LookupError):
            continue
    raise CsvError("文字コードを判別できません(UTF-8 / Shift_JIS(CP932) を試しました)")


def detect_delimiter(text: str) -> str:
    lines = [l for l in text.splitlines()[:30] if l.strip()]
    best, score = ",", -1
    for d in DELIMS:
        counts = [len(next(csv.reader([l], delimiter=d))) for l in lines]
        multi = [c for c in counts if c > 1]
        sc = len(multi) * 10 + (max(set(multi), key=multi.count) if multi else 0)
        if multi and sc > score:
            best, score = d, sc
    return best


def read_rows(text: str, delimiter: str) -> list[list[str]]:
    return [[c.strip() for c in row] for row in csv.reader(io.StringIO(text), delimiter=delimiter)]


_ERA = {"令和": 2018, "平成": 1988, "昭和": 1925, "R": 2018, "H": 1988, "S": 1925}


def parse_date(s: str) -> date | None:
    t = unicodedata.normalize("NFKC", s or "").strip()
    if not t:
        return None
    m = re.fullmatch(r"(\d{4})[/\-.年](\d{1,2})[/\-.月](\d{1,2})日?(?:[ T]\d{1,2}:\d{2}.*)?", t)
    if m:
        y, mo, d = map(int, m.groups())
    else:
        m = re.fullmatch(r"(令和|平成|昭和|[RHSrhs])\s*(\d{1,2}|元)[/\-.年](\d{1,2})[/\-.月](\d{1,2})日?", t)
        if not m:
            m2 = re.fullmatch(r"(\d{4})(\d{2})(\d{2})", t)
            if not m2:
                return None
            y, mo, d = map(int, m2.groups())
        else:
            era, yy, mo, d = m.groups()
            y = _ERA[era.upper() if era.isascii() else era] + (1 if yy == "元" else int(yy))
            mo, d = int(mo), int(d)
    try:
        return date(y, mo, d)
    except ValueError:
        return None


def parse_amount(s: str) -> int | None:
    t = unicodedata.normalize("NFKC", s or "").strip()
    if not t:
        return None
    neg = False
    if t[0] in "△▲" or t.startswith("-") or t.startswith("−") or (t.startswith("(") and t.endswith(")")):
        neg = True
    t = re.sub(r"[△▲−\-()¥￥円,\s+]", "", t)
    if not t.isdigit():
        return None
    v = int(t)
    return -v if neg else v


def _norm_head(s: str) -> str:
    return re.sub(r"[\s　]", "", unicodedata.normalize("NFKC", s or ""))


def find_header(rows: list[list[str]], profile: dict) -> int:
    """プロファイルの列名候補が日付+金額系で見つかる行を探す。無ければ -1(ヘッダー無し)。"""
    for i, row in enumerate(rows[:20]):
        heads = [_norm_head(c) for c in row]
        has_date = any(h in [_norm_head(a) for a in profile["date"]] for h in heads)
        has_amt = any(h in [_norm_head(a) for k in ("amount", "deposit", "withdrawal") for a in profile[k]] for h in heads)
        if has_date and has_amt:
            return i
    return -1


def map_from_header(headers: list[str], profile: dict) -> dict:
    hs = [_norm_head(h) for h in headers]
    out = {}
    for f in FIELDS:
        for alias in profile[f]:
            if _norm_head(alias) in hs:
                out[f] = hs.index(_norm_head(alias))
                break
    return out


def guess_mapping(rows: list[list[str]]) -> dict:
    """ヘッダーが無い/未知のとき、値の形から推定する(推定=要確認)。"""
    sample = rows[:30]
    ncol = max((len(r) for r in sample), default=0)
    date_c, num_cols, text_len = None, [], {}
    for c in range(ncol):
        vals = [r[c] for r in sample if c < len(r) and r[c]]
        if not vals:
            continue
        if date_c is None and sum(parse_date(v) is not None for v in vals) >= max(1, len(vals) * 0.5):
            date_c = c
        elif sum(parse_amount(v) is not None for v in vals) >= len(vals) * 0.5:
            num_cols.append(c)
        else:
            text_len[c] = sum(len(v) for v in vals) / len(vals)
    out = {}
    if date_c is not None:
        out["date"] = date_c
    if text_len:
        out["title"] = max(text_len, key=text_len.get)
    if num_cols:
        out["amount"] = num_cols[0]
    return out


def _cell(row, idx):
    return row[idx] if isinstance(idx, int) and 0 <= idx < len(row) else ""


def parse_rows(rows: list[list[str]], mapping: dict, header_row: int, invert_sign: bool):
    """→ (取り込み行, 失敗行, 無視した空行数)。金額は「支出=負」に揃える。"""
    good, bad, blank = [], [], 0
    for i, row in enumerate(rows[header_row + 1:], start=header_row + 2):  # i = 1始まりの行番号
        if not any(c for c in row):
            blank += 1
            continue
        ds, title = _cell(row, mapping.get("date")), _cell(row, mapping.get("title"))
        d = parse_date(ds)
        if d is None:
            if not ds and not _cell(row, mapping.get("amount")) and not _cell(row, mapping.get("withdrawal")) \
                    and not _cell(row, mapping.get("deposit")):
                blank += 1  # 合計行・注記行など
                continue
            bad.append({"ref": f"{i}行目", "reason": f"日付を解釈できません: {ds!r}"})
            continue
        if "amount" in mapping:
            a = parse_amount(_cell(row, mapping["amount"]))
            if a is None:
                bad.append({"ref": f"{i}行目", "reason": f"金額を解釈できません: {_cell(row, mapping['amount'])!r}"})
                continue
            amt = -a if invert_sign else a
        else:
            dep = parse_amount(_cell(row, mapping.get("deposit"))) or 0
            wd = parse_amount(_cell(row, mapping.get("withdrawal"))) or 0
            if not dep and not wd:
                bad.append({"ref": f"{i}行目", "reason": "入金・出金の金額が空です"})
                continue
            amt = abs(dep) - abs(wd)
        if amt == 0:
            bad.append({"ref": f"{i}行目", "reason": "金額が0です"})
            continue
        bal = parse_amount(_cell(row, mapping.get("balance"))) if "balance" in mapping else None
        good.append({"date": d, "amount": amt, "title": title, "ref": f"{i}行目", "balance": bal if bal is not None else ""})
    return good, bad, blank


# ---------------------------------------------------------------- プレビュー / 取り込み

def _build(opts: dict) -> dict:
    try:
        raw = base64.b64decode(opts.get("content_b64") or "", validate=True)
    except Exception:
        raise CsvError("ファイルの内容を読めません(base64が不正です)")
    text, enc = decode(raw, opts.get("encoding") or None)
    delim = opts.get("delimiter") or detect_delimiter(text)
    if delim not in DELIMS:
        raise CsvError("区切り文字が不正です")
    rows = read_rows(text, delim)
    if len(rows) > MAX_ROWS:
        raise CsvError(f"行数が多すぎます({MAX_ROWS}行まで)")
    pkey = opts.get("profile") or "generic"
    if pkey not in PROFILES:
        raise CsvError("未知のプロファイルです")
    prof = PROFILES[pkey]
    hdr = opts.get("header_row")
    hdr = find_header(rows, prof) if hdr is None else int(hdr)
    warnings = []
    mapping, msrc = {}, "manual"
    given = {k: int(v) for k, v in (opts.get("mapping") or {}).items() if k in FIELDS and v is not None and v != ""}
    if given:
        mapping = given
    elif hdr >= 0:
        mapping, msrc = map_from_header(rows[hdr], prof), "header"
    if not given and "date" not in mapping:
        guessed = guess_mapping(rows[hdr + 1:] if hdr >= 0 else rows)
        if guessed:
            mapping, msrc = {**guessed, **mapping}, "guess"
            warnings.append("列対応を値の形から推定しました。プレビューで確認し、違う場合は列を選び直してください。")
    if hdr < 0:
        warnings.append("ヘッダー行が見つかりません(ヘッダー無しとして扱います)。")
    if "date" not in mapping or not ({"amount", "deposit", "withdrawal"} & set(mapping)):
        warnings.append("日付列と金額列(または入金/出金列)を選んでください。")
    return {"rows": rows, "encoding": enc, "delimiter": delim, "header_row": hdr, "profile": pkey, "prof": prof,
            "mapping": mapping, "mapping_source": msrc, "warnings": warnings}


def _target_account(conn, actor, opts):
    if opts.get("account_id"):
        return repo._get(conn, "accounts", int(opts["account_id"]))
    na = opts.get("new_account")
    if na and na.get("name"):
        if na.get("kind") not in ("bank", "card", "cash", "other"):
            raise CsvError("新しい口座の種別が不正です")
        return repo.create_account(conn, actor, {"name": na["name"], "kind": na["kind"], "safety_level": 0,
                                                 "payment_account_id": na.get("payment_account_id")}, commit=False)
    return None


def run(conn, actor: str, opts: dict, commit: bool) -> dict:
    """commit=False はプレビュー(取り込みを実際に流して最後に rollback し、件数だけ返す)。"""
    b = _build(opts)
    rows, mapping = b["rows"], b["mapping"]
    out = {"encoding": b["encoding"], "delimiter": b["delimiter"], "header_row": b["header_row"], "profile": b["profile"],
           "profile_verified": b["prof"]["verified"], "mapping": mapping, "mapping_source": b["mapping_source"],
           "warnings": b["warnings"], "columns": _columns(rows, b["header_row"]),
           "sample": rows[: (b["header_row"] + 1 + 8) if b["header_row"] >= 0 else 8], "rows_total": len(rows),
           "fields": [{"key": f, "label": FIELD_LABEL[f]} for f in FIELDS]}
    if "date" not in mapping or not ({"amount", "deposit", "withdrawal"} & set(mapping)):
        if commit:
            raise CsvError("列対応が未確定です(日付列と金額列を選んでください)")
        out.update(ready=False, summary=None, plan=None, failures=[])
        return out
    if not conn.in_transaction:
        conn.execute("BEGIN")
    try:
        acct = _target_account(conn, actor, opts)
        invert = opts.get("invert_sign")
        if invert is None:
            invert = bool(acct and acct["kind"] == "card") or (b["prof"]["kind"] == "card")
        out["invert_sign"] = bool(invert)
        good, bad, blank = parse_rows(rows, mapping, b["header_row"], bool(invert))
        ds = [g["date"] for g in good]
        out["summary"] = {"count": len(good), "failed_rows": len(bad), "blank_rows": blank,
                          "date_from": min(ds).isoformat() if ds else None, "date_to": max(ds).isoformat() if ds else None,
                          "sum_in": sum(g["amount"] for g in good if g["amount"] > 0),
                          "sum_out": -sum(g["amount"] for g in good if g["amount"] < 0)}
        out["ready"] = bool(good) and acct is not None
        out["account"] = {"id": acct["id"], "name": acct["name"], "kind": acct["kind"]} if acct else None
        if acct is None:
            if commit:
                raise CsvError("取り込み先の口座を選んでください")
            out.update(plan=None, failures=bad[:50], message="取り込み先の口座を選んでください")
            conn.rollback()
            return out
        ing.assign_source_ids(good, f"a{acct['id']}")
        res = ing.ingest_rows(conn, actor, "csv", acct, good)
        out["plan"] = {k: res[k] for k in ("inserted", "inserted_review", "matched", "duplicate", "ignored", "ignored_total", "failed",
                                          "recurring_linked", "recurring_review")}
        out["samples"] = res["samples"]
        out["failures"] = (bad + res["failures"])[:50]
        out["failed_total"] = len(bad) + res["failed"]
        if commit:
            if not good:
                raise CsvError("取り込める行がありません")
            ok = res["inserted"] + res["inserted_review"] + res["matched"] + res["duplicate"] + res["ignored_total"] > 0
            repo.record_sync(conn, actor, "csv_import", ok,
                             None if ok else "取り込めた行がありません", commit=False)
            if ok:
                repo.update_connection(conn, actor, "csv_import", {"status": "connected"}, commit=False)
            repo.audit(conn, actor, "csv_import", "csv", None, {"account_id": acct["id"], "rows": len(good),
                                                                "inserted": res["inserted"] + res["inserted_review"],
                                                                "matched": res["matched"]})
            conn.commit()
            out["committed"] = True
        else:
            conn.rollback()
    except Exception:
        conn.rollback()
        raise
    return out


def _columns(rows, hdr):
    n = max((len(r) for r in rows[:50]), default=0)
    heads = rows[hdr] if hdr >= 0 else []
    first = rows[hdr + 1] if len(rows) > hdr + 1 else []
    return [{"index": i, "header": heads[i] if i < len(heads) else "", "example": first[i] if i < len(first) else ""}
            for i in range(n)]
