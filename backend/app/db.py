"""SQLite storage for upload batches and files. One user, one database file."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from typing import Any, Iterator

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS batches (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS files (
    id TEXT PRIMARY KEY,
    batch_id TEXT NOT NULL REFERENCES batches(id),
    name TEXT NOT NULL,
    rel_path TEXT NOT NULL,
    category TEXT,
    district TEXT,
    district_source TEXT,
    warning TEXT,
    status TEXT NOT NULL,          -- parsed | skipped | error
    status_reason TEXT,
    size INTEGER,
    sha256 TEXT,
    stored_path TEXT,
    sheet_count INTEGER,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    spec TEXT NOT NULL,            -- 조회 명세 JSON (engine.spec.Job)
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS chats (
    id TEXT PRIMARY KEY,
    batch_id TEXT NOT NULL REFERENCES batches(id),
    messages TEXT NOT NULL,        -- Claude API conversation, append-only
    transcript TEXT NOT NULL,      -- what the screen shows: [{role, text, tools, proposal}]
    updated_at TEXT NOT NULL
);
"""


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)


def rows(sql: str, *params: Any) -> list[dict[str, Any]]:
    with connect() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def execute(sql: str, *params: Any) -> None:
    with connect() as conn:
        conn.execute(sql, params)
