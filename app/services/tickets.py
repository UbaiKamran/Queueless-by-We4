import sqlite3

from app import clock
from app.db import transaction
from app.errors import ApiError
from app.schemas import PRIORITY_TO_INT


def format_token(prefix: str, number: int) -> str:
    return f"{prefix}-{number:03d}"


def join(conn: sqlite3.Connection, queue_id: int, customer_ref: str | None = None, priority: str = "normal") -> dict:
    with transaction(conn):
        q = conn.execute("SELECT prefix, next_number FROM queues WHERE id = ?", (queue_id,)).fetchone()
        if q is None:
            raise ApiError(404, "queue_not_found", f"queue {queue_id} does not exist")
        if customer_ref is not None and conn.execute(
            "SELECT 1 FROM tickets WHERE queue_id = ? AND customer_ref = ? AND status IN ('waiting','serving')",
            (queue_id, customer_ref),
        ).fetchone():
            raise ApiError(409, "duplicate_customer", "this customer already has an active ticket in this queue")
        number = q["next_number"]
        token = format_token(q["prefix"], number)
        conn.execute(
            "INSERT INTO tickets(queue_id, number, token_code, customer_ref, priority, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, 'waiting', ?)",
            (queue_id, number, token, customer_ref, PRIORITY_TO_INT[priority], clock.now()),
        )
        conn.execute("UPDATE queues SET next_number = next_number + 1 WHERE id = ?", (queue_id,))
    return get_ticket_row(conn, token)


def get_ticket_row(conn: sqlite3.Connection, token: str) -> dict:
    row = conn.execute("SELECT * FROM tickets WHERE token_code = ?", (token.upper(),)).fetchone()
    if row is None:
        raise ApiError(404, "ticket_not_found", f"ticket {token.upper()} does not exist")
    return dict(row)


def call_next(conn: sqlite3.Connection, counter_id: int) -> dict:
    with transaction(conn):
        c = conn.execute("SELECT status FROM counters WHERE id = ?", (counter_id,)).fetchone()
        if c is None:
            raise ApiError(404, "counter_not_found", f"counter {counter_id} does not exist")
        if c["status"] != "open":
            raise ApiError(409, "counter_closed", "a closed counter cannot call customers")
        busy = conn.execute(
            "SELECT token_code FROM tickets WHERE counter_id = ? AND status = 'serving'", (counter_id,)
        ).fetchone()
        if busy:
            raise ApiError(409, "counter_busy", f"counter is still serving {busy[0]}; serve, skip or cancel it first")
        row = conn.execute(
            """
            UPDATE tickets SET status = 'serving', counter_id = :c, called_at = :now
            WHERE id = (SELECT id FROM tickets
                        WHERE status = 'waiting'
                          AND queue_id IN (SELECT queue_id FROM counter_queues WHERE counter_id = :c)
                        ORDER BY priority DESC, id ASC LIMIT 1)
              AND status = 'waiting'
            RETURNING token_code
            """,
            {"c": counter_id, "now": clock.now()},
        ).fetchone()
        if row is None:
            raise ApiError(404, "no_waiting_customers", "no customer is waiting in this counter's queues")
    return get_ticket_row(conn, row[0])


def _explain_failure(conn: sqlite3.Connection, token: str, counter_id: int | None, action: str) -> ApiError:
    t = get_ticket_row(conn, token)  # raises 404 for unknown tokens
    if t["status"] != "serving" and action != "cancel":
        return ApiError(409, "invalid_state", f"cannot {action} a ticket that is {t['status']}")
    if action == "cancel":
        return ApiError(409, "invalid_state", f"cannot cancel a ticket that is {t['status']}")
    if t["counter_id"] != counter_id:
        return ApiError(409, "wrong_counter", f"ticket {t['token_code']} is being served by counter {t['counter_id']}")
    return ApiError(409, "conflict", "ticket changed state concurrently; reload and retry")


def _require_counter(conn: sqlite3.Connection, counter_id: int) -> None:
    if not conn.execute("SELECT 1 FROM counters WHERE id = ?", (counter_id,)).fetchone():
        raise ApiError(404, "counter_not_found", f"counter {counter_id} does not exist")


def serve(conn: sqlite3.Connection, token: str, counter_id: int) -> dict:
    token = token.upper()
    now = clock.now()
    with transaction(conn):
        _require_counter(conn, counter_id)
        row = conn.execute(
            "UPDATE tickets SET status = 'served', completed_at = ? "
            "WHERE token_code = ? AND status = 'serving' AND counter_id = ? "
            "RETURNING id, queue_id, called_at",
            (now, token, counter_id),
        ).fetchone()
        if row is None:
            raise _explain_failure(conn, token, counter_id, "serve")
        conn.execute(
            "INSERT INTO service_log(ticket_id, queue_id, counter_id, duration_seconds) VALUES (?, ?, ?, ?)",
            (row["id"], row["queue_id"], counter_id, max(0, now - row["called_at"])),
        )
    return get_ticket_row(conn, token)


def skip(conn: sqlite3.Connection, token: str, counter_id: int) -> dict:
    token = token.upper()
    with transaction(conn):
        _require_counter(conn, counter_id)
        cur = conn.execute(
            "UPDATE tickets SET status = 'skipped', completed_at = ? "
            "WHERE token_code = ? AND status = 'serving' AND counter_id = ?",
            (clock.now(), token, counter_id),
        )
        if cur.rowcount == 0:
            raise _explain_failure(conn, token, counter_id, "skip")
    return get_ticket_row(conn, token)


def cancel(conn: sqlite3.Connection, token: str) -> dict:
    token = token.upper()
    with transaction(conn):
        cur = conn.execute(
            "UPDATE tickets SET status = 'cancelled', completed_at = ? "
            "WHERE token_code = ? AND status IN ('waiting', 'serving')",
            (clock.now(), token),
        )
        if cur.rowcount == 0:
            raise _explain_failure(conn, token, None, "cancel")
    return get_ticket_row(conn, token)
