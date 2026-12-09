import os
import sqlite3
from contextlib import contextmanager

DB_PATH = os.environ.get("QUEUELESS_DB", "queueless.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS queues (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    prefix TEXT NOT NULL UNIQUE,
    next_number INTEGER NOT NULL DEFAULT 1,
    default_service_seconds INTEGER NOT NULL DEFAULT 300
);
CREATE TABLE IF NOT EXISTS counters (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'closed'))
);
CREATE TABLE IF NOT EXISTS counter_queues (
    counter_id INTEGER NOT NULL REFERENCES counters(id),
    queue_id INTEGER NOT NULL REFERENCES queues(id),
    PRIMARY KEY (counter_id, queue_id)
);
CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY,
    queue_id INTEGER NOT NULL REFERENCES queues(id),
    number INTEGER NOT NULL,
    token_code TEXT NOT NULL UNIQUE,
    customer_ref TEXT,
    priority INTEGER NOT NULL DEFAULT 0 CHECK (priority IN (0, 1, 2)),
    status TEXT NOT NULL CHECK (status IN ('waiting', 'serving', 'served', 'skipped', 'cancelled')),
    counter_id INTEGER REFERENCES counters(id),
    created_at INTEGER NOT NULL,
    called_at INTEGER,
    completed_at INTEGER,
    UNIQUE (queue_id, number)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_active_customer ON tickets(queue_id, customer_ref)
    WHERE customer_ref IS NOT NULL AND status IN ('waiting', 'serving');
CREATE INDEX IF NOT EXISTS ix_tickets_order ON tickets(queue_id, status, priority DESC, id);
CREATE INDEX IF NOT EXISTS ix_tickets_counter ON tickets(counter_id, status);
CREATE TABLE IF NOT EXISTS service_log (
    id INTEGER PRIMARY KEY,
    ticket_id INTEGER NOT NULL REFERENCES tickets(id),
    queue_id INTEGER NOT NULL REFERENCES queues(id),
    counter_id INTEGER NOT NULL REFERENCES counters(id),
    duration_seconds INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_service_log ON service_log(counter_id, queue_id, id);
"""


def connect(path: str | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(path or DB_PATH, isolation_level=None, check_same_thread=False, timeout=5)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db(path: str | None = None) -> None:
    conn = connect(path)
    try:
        conn.executescript(SCHEMA)
    finally:
        conn.close()


@contextmanager
def transaction(conn: sqlite3.Connection):
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


def get_conn():
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()
