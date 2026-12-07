"""SQLite storage for services, links, dismissed recommendations and the activity log.

One file, `weaveflow.db` in the data directory (an existing `intelligentflow.db` is still used).
Each call opens a short-lived connection; WAL mode lets the reconciler write while the API reads.
"""

import json
import os
import secrets
import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager

from backend.settings import data_dir

_lock = threading.Lock()
_ready: set[str] = set()
_generation = 0

SCHEMA = """
CREATE TABLE IF NOT EXISTS services (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    base_url TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL DEFAULT 'unknown',
    source TEXT NOT NULL DEFAULT 'manual',
    credential TEXT NOT NULL DEFAULT '',
    enabled INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'unknown',
    last_error TEXT NOT NULL DEFAULT '',
    snapshot TEXT NOT NULL DEFAULT '{}',
    owner TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    probed_at INTEGER
);
CREATE TABLE IF NOT EXISTS links (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    provider_id TEXT NOT NULL,
    consumer_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    detail TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL DEFAULT '{}',
    created_by TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL,
    checked_at INTEGER,
    UNIQUE (kind, provider_id, consumer_id)
);
CREATE TABLE IF NOT EXISTS dismissed (
    key TEXT PRIMARY KEY,
    username TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    id TEXT PRIMARY KEY,
    at INTEGER NOT NULL,
    actor TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL,
    target TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL,
    ok INTEGER NOT NULL DEFAULT 1,
    detail TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS events_at ON events(at);
"""


def _changed() -> None:
    global _generation
    with _lock:
        _generation += 1


def generation() -> int:
    """Goes up after every committed write, so readers can keep tables in memory until it moves."""
    return _generation


class TableCache:
    """All rows of one table, read once and kept until the next write anywhere in the database.

    The registry and its links are small and read many times per request (the planner
    reads each service several times), while the data directory may be on slow network
    storage, so one query per change is far cheaper than one per read.
    """

    def __init__(self, query: str):
        self.query = query
        self.rows: tuple = ()
        self.seen: tuple = ()
        self.lock = threading.Lock()

    def all(self) -> tuple:
        current = (generation(), str(data_dir()))
        with self.lock:
            if self.seen == current:
                return self.rows
        with connection() as conn:
            rows = tuple(conn.execute(self.query).fetchall())
        with self.lock:
            self.rows, self.seen = rows, current
        return rows


@contextmanager
def connection() -> Iterator[sqlite3.Connection]:
    database = data_dir() / "weaveflow.db"
    legacy = data_dir() / "intelligentflow.db"
    if legacy.exists() and not database.exists():
        database = legacy
    key = str(database)
    missing = not database.exists()
    conn = sqlite3.connect(database, timeout=30)
    conn.row_factory = sqlite3.Row
    if key not in _ready or missing:
        with _lock:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(SCHEMA)
            _ready.add(key)
        try:
            os.chmod(database, 0o600)
        except OSError:
            pass
    try:
        yield conn
        conn.commit()
        if conn.total_changes:
            _changed()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def now_ms() -> int:
    return int(time.time() * 1000)


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(6)}"


def loads(value: str, default):
    if not value:
        return default
    try:
        return json.loads(value)
    except ValueError:
        return default


def dumps(value) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)
