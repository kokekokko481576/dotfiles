"""
wani固有データ用SQLite(Phase 1: 金銭ドメイン)。

- 実行時パスは環境変数 WANI_DB_PATH(未設定なら DATA_DIR/wani.db)。テストは一時パスを渡す。
- マイグレーションは MIGRATIONS の追記方式(適用済みは schema_migrations で管理)。
  既存のJSON保存(store.py)には触れない。タスクの正はGitHub Projectsのまま。
- 金額は円の整数。日付はISO文字列(YYYY-MM-DD)。秘密値(口座番号・認証情報)は列を持たない。
"""
import os
import sqlite3
import threading
from pathlib import Path

DEFAULT_DATA_DIR = os.environ.get("DATA_DIR", "/app/data")


def db_path() -> Path:
    return Path(os.environ.get("WANI_DB_PATH") or Path(DEFAULT_DATA_DIR) / "wani.db")


_V1 = """
CREATE TABLE accounts (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  kind TEXT NOT NULL CHECK (kind IN ('bank','cash','other','card')),
  safety_level INTEGER,                       -- 口座別の安全水準(円)。未設定=NULL
  closing_day INTEGER CHECK (closing_day BETWEEN 1 AND 31),   -- カードの締め日(31=月末)
  payment_day INTEGER CHECK (payment_day BETWEEN 1 AND 31),   -- カードの引き落とし日
  payment_month_offset INTEGER NOT NULL DEFAULT 1,            -- 締め月から何か月後に引き落とすか
  payment_account_id INTEGER REFERENCES accounts(id),         -- カードの引き落とし口座
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL
);

CREATE TABLE balance_snapshots (
  id INTEGER PRIMARY KEY,
  account_id INTEGER NOT NULL REFERENCES accounts(id),
  as_of TEXT NOT NULL,                        -- この日(当日分まで)の実残高
  amount INTEGER NOT NULL,
  source TEXT NOT NULL DEFAULT 'manual',
  created_at TEXT NOT NULL
);
CREATE INDEX idx_snapshots_account ON balance_snapshots(account_id, as_of);

CREATE TABLE recurring_events (
  id INTEGER PRIMARY KEY,
  title TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('income','expense')),
  cost_class TEXT NOT NULL CHECK (cost_class IN ('fixed','semi_fixed')),  -- 変動費(食費等)は登録不可
  amount INTEGER NOT NULL CHECK (amount > 0),
  amount_is_estimate INTEGER NOT NULL DEFAULT 0,                          -- 1=見込み値
  account_id INTEGER NOT NULL REFERENCES accounts(id),
  day_of_month INTEGER NOT NULL CHECK (day_of_month BETWEEN 1 AND 31),   -- 月末超えは月末に丸める
  start_date TEXT NOT NULL,
  end_date TEXT,
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL
);

CREATE TABLE money_events (
  id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL CHECK (kind IN ('income','expense','transfer','reimbursement')),
  status TEXT NOT NULL CHECK (status IN ('planned','committed','settled','cancelled')),
  title TEXT NOT NULL,
  amount INTEGER NOT NULL CHECK (amount > 0),
  account_id INTEGER REFERENCES accounts(id),       -- 残高が動く口座(カード購入は引き落とし口座)
  from_account_id INTEGER REFERENCES accounts(id),  -- transfer のみ
  to_account_id INTEGER REFERENCES accounts(id),
  card_account_id INTEGER REFERENCES accounts(id),  -- カード購入のときのカード
  committed_at TEXT,                                -- 支出確定日(購入日など)
  cashflow_at TEXT NOT NULL,                        -- 実際の引き落とし・入金日
  recurring_id INTEGER REFERENCES recurring_events(id),
  recurring_period TEXT,                            -- 'YYYY-MM'(定期イベントのどの回を置き換えるか)
  needs_review INTEGER NOT NULL DEFAULT 0,
  review_note TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  CHECK ((kind = 'transfer' AND from_account_id IS NOT NULL AND to_account_id IS NOT NULL
          AND from_account_id <> to_account_id AND account_id IS NULL)
      OR (kind <> 'transfer' AND account_id IS NOT NULL))
);
CREATE INDEX idx_events_cashflow ON money_events(cashflow_at);
-- 同じ定期イベントの同じ回を確定イベントが2つ持つ=二重計上、をDBで防ぐ
CREATE UNIQUE INDEX uq_events_recurring_period ON money_events(recurring_id, recurring_period)
  WHERE recurring_id IS NOT NULL AND status IN ('committed','settled');

-- 取り込み元ごとのID。(source, source_id) の一意制約が重複取り込み防止キー。
-- 同じ購入が複数経路から来たら、1イベントに複数のsource行がぶら下がる
CREATE TABLE event_sources (
  id INTEGER PRIMARY KEY,
  event_id INTEGER NOT NULL REFERENCES money_events(id) ON DELETE CASCADE,
  source TEXT NOT NULL,
  source_id TEXT NOT NULL,
  seen_at TEXT NOT NULL,
  UNIQUE (source, source_id)
);

CREATE TABLE sync_states (
  source TEXT PRIMARY KEY,
  status TEXT NOT NULL CHECK (status IN ('never','ok','error')),
  last_success_at TEXT,
  last_attempt_at TEXT,
  last_error TEXT
);

CREATE TABLE audit_log (
  id INTEGER PRIMARY KEY,
  at TEXT NOT NULL,
  actor TEXT NOT NULL,
  action TEXT NOT NULL,
  entity TEXT NOT NULL,
  entity_id INTEGER,
  detail TEXT
);
"""

_V2 = """
-- 安全水準は任意設定(初期値0円)。未設定(NULL)は0円として扱う
UPDATE accounts SET safety_level = 0 WHERE safety_level IS NULL;

-- 接続一覧の土台。状態だけを持ち、認証情報(トークン・パスワード等)は一切保存しない。
-- 接続の定義(名前・取り込み方法)は money_repo.CONNECTIONS、最終同期は sync_states を参照する
CREATE TABLE connections (
  key TEXT PRIMARY KEY,
  status TEXT NOT NULL CHECK (status IN ('not_configured','connected','needs_reauth','error','disabled')),
  needs_reauth INTEGER NOT NULL DEFAULT 0,
  note TEXT,
  updated_at TEXT NOT NULL
);
"""

_V3 = """
-- 外部ソース(マネーフォワードME等)の口座キーとwaniの口座の対応、口座ごとの同期状態。
-- 認証情報は持たない(キーは「yucho」のような任意の識別子)。
CREATE TABLE account_links (
  source TEXT NOT NULL,
  ext_key TEXT NOT NULL,
  account_id INTEGER NOT NULL REFERENCES accounts(id),
  status TEXT NOT NULL DEFAULT 'never' CHECK (status IN ('never','ok','error','reauth')),
  last_success_at TEXT,                         -- wani がこの口座のデータを受け取れた時刻
  last_attempt_at TEXT,
  source_updated_at TEXT,                       -- 取得元(MF側)がその口座を最後に更新した時刻
  last_error TEXT,
  created_at TEXT NOT NULL,
  PRIMARY KEY (source, ext_key)
);

-- 取り込んだが残高に影響させない明細(カード引落・口座間振替・カード返金)。
-- 再取り込みで再び判定しないための冪等キーと、「除外した件数」を見せるために残す
CREATE TABLE ignored_txns (
  id INTEGER PRIMARY KEY,
  source TEXT NOT NULL,
  source_id TEXT NOT NULL,
  account_id INTEGER NOT NULL REFERENCES accounts(id),
  txn_date TEXT NOT NULL,
  amount INTEGER NOT NULL,                      -- 符号つき(支出は負)
  title TEXT NOT NULL,
  reason TEXT NOT NULL CHECK (reason IN ('card_payment','transfer','refund')),
  created_at TEXT NOT NULL,
  UNIQUE (source, source_id)
);
"""

_V4 = """
-- 定期イベントの支払い元にカードを選べるようにする。card_account_id があれば、発生日=カード利用日として
-- カードの締め日・引落日から引き落とし日を計算し、account_id(=カードの引落口座)から出す
ALTER TABLE recurring_events ADD COLUMN card_account_id INTEGER REFERENCES accounts(id);
"""

_V5 = """
-- 定期イベントの「明細表記」(照合用の別名。JSON配列)。表示名とは別に持つ(ADR 0018)
ALTER TABLE recurring_events ADD COLUMN aliases TEXT NOT NULL DEFAULT '[]';
-- 明細と定期の照合が曖昧だったときの候補(定期IDのJSON配列)。確認待ちで本人が選ぶ
ALTER TABLE money_events ADD COLUMN recurring_candidates TEXT;
"""

MIGRATIONS = [(1, _V1), (2, _V2), (3, _V3), (4, _V4), (5, _V5)]

_lock = threading.Lock()
_migrated: set[str] = set()


def migrate(conn: sqlite3.Connection) -> int:
    conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations "
                 "(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)")
    done = {r[0] for r in conn.execute("SELECT version FROM schema_migrations")}
    for version, sql in MIGRATIONS:
        if version in done:
            continue
        conn.executescript("BEGIN;\n" + sql + "\n"
                           f"INSERT INTO schema_migrations VALUES ({version}, datetime('now'));\nCOMMIT;")
    return max(v for v, _ in MIGRATIONS)


def connect(path: str | Path | None = None) -> sqlite3.Connection:
    """接続を返す(初回は親ディレクトリ作成+マイグレーション)。呼び出し側がcloseする。"""
    p = Path(path) if path else db_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    # FastAPIは依存関係の生成と後始末を別スレッドで実行しうる。接続は1リクエスト専有で
    # 同時には使わないので、スレッド間の受け渡しを許可する(許可しないとclose時に例外)
    conn = sqlite3.connect(p, timeout=10, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    key = str(p.resolve())
    with _lock:
        if key not in _migrated:
            migrate(conn)
            _migrated.add(key)
    return conn
