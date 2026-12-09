import sqlite3

from app.schemas import INT_TO_PRIORITY
from app.services import eta
from app.services.queues import get_queue

NO_OPEN_COUNTER = "no_open_counter"


def position_of(conn: sqlite3.Connection, t: dict) -> int:
    (ahead,) = conn.execute(
        "SELECT COUNT(*) FROM tickets WHERE queue_id = ? AND status = 'waiting' "
        "AND (priority > ? OR (priority = ? AND id < ?))",
        (t["queue_id"], t["priority"], t["priority"], t["id"]),
    ).fetchone()
    return ahead + 1


def ticket_view(conn: sqlite3.Connection, t: dict) -> dict:
    position = ahead = eta_seconds = reason = None
    if t["status"] == "waiting":
        position = position_of(conn, t)
        ahead = position - 1
        eta_seconds = eta.eta_for_ahead(eta.counter_loads(conn, t["queue_id"]), ahead)
        if eta_seconds is None:
            reason = NO_OPEN_COUNTER
    elif t["status"] == "serving":
        eta_seconds = 0
    return {
        "token": t["token_code"],
        "queue_id": t["queue_id"],
        "customer_ref": t["customer_ref"],
        "priority": INT_TO_PRIORITY[t["priority"]],
        "status": t["status"],
        "counter_id": t["counter_id"],
        "position": position,
        "ahead": ahead,
        "eta_seconds": eta_seconds,
        "eta_reason": reason,
        "created_at": t["created_at"],
        "called_at": t["called_at"],
        "completed_at": t["completed_at"],
    }


def queue_status(conn: sqlite3.Connection, queue_id: int) -> dict:
    # One read transaction so every section reflects the same snapshot.
    conn.execute("BEGIN")
    try:
        q = get_queue(conn, queue_id)
        loads = eta.counter_loads(conn, queue_id)
        sim = eta.EtaSimulator(loads)
        waiting = []
        for i, t in enumerate(conn.execute(
            "SELECT token_code, priority FROM tickets WHERE queue_id = ? AND status = 'waiting' "
            "ORDER BY priority DESC, id ASC",
            (queue_id,),
        ), start=1):
            eta_seconds = None
            if sim.available:
                eta_seconds = sim.peek()
                sim.assign_one()
            waiting.append({
                "token": t["token_code"],
                "position": i,
                "priority": INT_TO_PRIORITY[t["priority"]],
                "eta_seconds": eta_seconds,
            })
        serving = [
            {"token": r["token_code"], "counter_id": r["counter_id"], "since": r["called_at"]}
            for r in conn.execute(
                "SELECT token_code, counter_id, called_at FROM tickets "
                "WHERE queue_id = ? AND status = 'serving' ORDER BY called_at, id",
                (queue_id,),
            )
        ]
        counters = [
            {"id": r["id"], "name": r["name"], "status": r["status"], "serving_token": r["serving_token"]}
            for r in conn.execute(
                """
                SELECT c.id, c.name, c.status,
                       (SELECT token_code FROM tickets t
                        WHERE t.counter_id = c.id AND t.status = 'serving') AS serving_token
                FROM counters c JOIN counter_queues cq ON cq.counter_id = c.id
                WHERE cq.queue_id = ? ORDER BY c.id
                """,
                (queue_id,),
            )
        ]
        counts = {s: 0 for s in ("waiting", "serving", "served", "skipped", "cancelled")}
        for r in conn.execute(
            "SELECT status, COUNT(*) AS n FROM tickets WHERE queue_id = ? GROUP BY status", (queue_id,)
        ):
            counts[r["status"]] = r["n"]
    finally:
        conn.execute("COMMIT")
    return {
        "queue": {"id": q["id"], "name": q["name"], "prefix": q["prefix"]},
        "open_counters": len(loads),
        "eta_reason": None if loads else NO_OPEN_COUNTER,
        "serving": serving,
        "waiting": waiting,
        "counters": counters,
        "counts": counts,
    }
