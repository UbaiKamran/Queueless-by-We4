import sqlite3

from app.db import transaction
from app.errors import ApiError


def create_queue(conn: sqlite3.Connection, name: str, prefix: str, default_service_seconds: int = 300) -> dict:
    with transaction(conn):
        dup = conn.execute(
            "SELECT name, prefix FROM queues WHERE name = ? OR prefix = ?", (name, prefix)
        ).fetchone()
        if dup:
            field = "name" if dup["name"] == name else "prefix"
            raise ApiError(409, f"duplicate_queue_{field}", f"a queue with this {field} already exists")
        cur = conn.execute(
            "INSERT INTO queues(name, prefix, default_service_seconds) VALUES (?, ?, ?)",
            (name, prefix, default_service_seconds),
        )
    return get_queue(conn, cur.lastrowid)


def get_queue(conn: sqlite3.Connection, queue_id: int) -> dict:
    row = conn.execute(
        "SELECT id, name, prefix, default_service_seconds FROM queues WHERE id = ?", (queue_id,)
    ).fetchone()
    if row is None:
        raise ApiError(404, "queue_not_found", f"queue {queue_id} does not exist")
    return dict(row)


def list_queues(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute("SELECT id, name, prefix, default_service_seconds FROM queues ORDER BY id")
    return [dict(r) for r in rows]


def delete_queue(conn: sqlite3.Connection, queue_id: int) -> int:
    """Delete a queue with all its tickets (history too). Returns how many waiting/serving customers were removed."""
    with transaction(conn):
        if not conn.execute("SELECT 1 FROM queues WHERE id = ?", (queue_id,)).fetchone():
            raise ApiError(404, "queue_not_found", f"queue {queue_id} does not exist")
        (removed,) = conn.execute(
            "SELECT COUNT(*) FROM tickets WHERE queue_id = ? AND status IN ('waiting', 'serving')", (queue_id,)
        ).fetchone()
        conn.execute("DELETE FROM service_log WHERE queue_id = ?", (queue_id,))
        conn.execute("DELETE FROM tickets WHERE queue_id = ?", (queue_id,))
        conn.execute("DELETE FROM counter_queues WHERE queue_id = ?", (queue_id,))
        conn.execute("DELETE FROM queues WHERE id = ?", (queue_id,))
    return removed
