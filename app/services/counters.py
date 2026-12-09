import sqlite3

from app.db import transaction
from app.errors import ApiError


def create_counter(conn: sqlite3.Connection, name: str, queue_ids: list[int]) -> dict:
    with transaction(conn):
        if conn.execute("SELECT 1 FROM counters WHERE name = ?", (name,)).fetchone():
            raise ApiError(409, "duplicate_counter_name", "a counter with this name already exists")
        for qid in queue_ids:
            if not conn.execute("SELECT 1 FROM queues WHERE id = ?", (qid,)).fetchone():
                raise ApiError(404, "queue_not_found", f"queue {qid} does not exist")
        cur = conn.execute("INSERT INTO counters(name) VALUES (?)", (name,))
        conn.executemany(
            "INSERT INTO counter_queues(counter_id, queue_id) VALUES (?, ?)",
            [(cur.lastrowid, qid) for qid in queue_ids],
        )
    return get_counter(conn, cur.lastrowid)


def get_counter(conn: sqlite3.Connection, counter_id: int) -> dict:
    row = conn.execute("SELECT id, name, status FROM counters WHERE id = ?", (counter_id,)).fetchone()
    if row is None:
        raise ApiError(404, "counter_not_found", f"counter {counter_id} does not exist")
    out = dict(row)
    out["queue_ids"] = [
        r[0] for r in conn.execute(
            "SELECT queue_id FROM counter_queues WHERE counter_id = ? ORDER BY queue_id", (counter_id,)
        )
    ]
    serving = conn.execute(
        "SELECT token_code FROM tickets WHERE counter_id = ? AND status = 'serving'", (counter_id,)
    ).fetchone()
    out["serving_token"] = serving[0] if serving else None
    return out


def set_status(conn: sqlite3.Connection, counter_id: int, status: str) -> dict:
    with transaction(conn):
        if not conn.execute("SELECT 1 FROM counters WHERE id = ?", (counter_id,)).fetchone():
            raise ApiError(404, "counter_not_found", f"counter {counter_id} does not exist")
        conn.execute("UPDATE counters SET status = ? WHERE id = ?", (status, counter_id))
        if status == "closed":
            # Ticket keeps its id and priority, so ORDER BY priority DESC, id puts it back in its original place.
            conn.execute(
                "UPDATE tickets SET status = 'waiting', counter_id = NULL, called_at = NULL "
                "WHERE counter_id = ? AND status = 'serving'",
                (counter_id,),
            )
    return get_counter(conn, counter_id)


def list_counters(conn: sqlite3.Connection) -> list[dict]:
    ids = [r[0] for r in conn.execute("SELECT id FROM counters ORDER BY id")]
    return [get_counter(conn, i) for i in ids]


def delete_counter(conn: sqlite3.Connection, counter_id: int) -> int:
    """Delete a counter and the customer it is serving. Returns how many customers were removed (0 or 1)."""
    with transaction(conn):
        if not conn.execute("SELECT 1 FROM counters WHERE id = ?", (counter_id,)).fetchone():
            raise ApiError(404, "counter_not_found", f"counter {counter_id} does not exist")
        removed = conn.execute(
            "DELETE FROM tickets WHERE counter_id = ? AND status = 'serving'", (counter_id,)
        ).rowcount
        conn.execute("DELETE FROM service_log WHERE counter_id = ?", (counter_id,))
        conn.execute("UPDATE tickets SET counter_id = NULL WHERE counter_id = ?", (counter_id,))
        conn.execute("DELETE FROM counter_queues WHERE counter_id = ?", (counter_id,))
        conn.execute("DELETE FROM counters WHERE id = ?", (counter_id,))
    return removed
