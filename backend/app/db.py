from __future__ import annotations
import sqlite3
from contextlib import contextmanager
from app.config import DB_PATH

SCHEMA = '''
CREATE TABLE IF NOT EXISTS axes (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  pos REAL NOT NULL,
  soft_min REAL NOT NULL,
  soft_max REAL NOT NULL,
  vel_limit REAL NOT NULL,
  state TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS commands (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  axis_id TEXT NOT NULL,
  kind TEXT NOT NULL,
  target REAL,
  speed REAL,
  status TEXT NOT NULL,
  note TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS segments (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  axis_id TEXT NOT NULL,
  waypoints TEXT NOT NULL,
  status TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS policy (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  soft_limit TEXT NOT NULL,
  speed_cap TEXT NOT NULL,
  estop_clears_queue INTEGER NOT NULL,
  require_interlock INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS estop (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  engaged INTEGER NOT NULL,
  reason TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS interlocks (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  closed INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS half_cut (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  command_id INTEGER,
  phase TEXT NOT NULL,
  note TEXT DEFAULT '',
  axis_id TEXT DEFAULT '',
  mid_pos REAL,
  window_seconds REAL,
  deadline_ts REAL,
  timeout_mode TEXT DEFAULT '',
  timeout_state TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS hang_policy (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  timeout_mode TEXT NOT NULL,
  window_seconds REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  at TEXT NOT NULL DEFAULT (datetime('now')),
  kind TEXT NOT NULL,
  detail TEXT NOT NULL
);
'''

# 老库补列：列已存在时跳过。
_MIGRATIONS = [
    "ALTER TABLE half_cut ADD COLUMN axis_id TEXT DEFAULT ''",
    "ALTER TABLE half_cut ADD COLUMN mid_pos REAL",
    "ALTER TABLE half_cut ADD COLUMN window_seconds REAL",
    "ALTER TABLE half_cut ADD COLUMN deadline_ts REAL",
    "ALTER TABLE half_cut ADD COLUMN timeout_mode TEXT DEFAULT ''",
    "ALTER TABLE half_cut ADD COLUMN timeout_state TEXT DEFAULT ''",
]


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    for sql in _MIGRATIONS:
        try:
            con.execute(sql)
            con.commit()
        except sqlite3.OperationalError:
            pass  # 列已存在
    # 晾置规单例：永不缺行，权威口始终可读
    row = con.execute("SELECT id FROM hang_policy WHERE id=1").fetchone()
    if row is None:
        con.execute(
            "INSERT INTO hang_policy(id, timeout_mode, window_seconds) VALUES (1, 'hold', 8)"
        )
        con.commit()
    return con


@contextmanager
def db():
    con = connect()
    try:
        yield con
        con.commit()
    finally:
        con.close()


def rows(con, sql, args=()):
    return [dict(r) for r in con.execute(sql, args).fetchall()]


def one(con, sql, args=()):
    r = con.execute(sql, args).fetchone()
    return dict(r) if r else None


def log(con, kind: str, detail: str) -> None:
    con.execute("INSERT INTO events(kind, detail) VALUES (?, ?)", (kind, detail))
