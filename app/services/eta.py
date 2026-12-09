"""Wait-time estimation, computed on read.

Each open counter assigned to the queue is modelled by the time it becomes free (its current
customer's remaining service time, or 0 if idle) and its own average service time. Customers ahead
are handed, in order, to whichever counter frees up first; a customer's ETA is the moment the
earliest counter frees up after everyone ahead of them has been assigned.
"""
import heapq
import math
import sqlite3
from dataclasses import dataclass

from app import clock

HISTORY = 10


@dataclass
class CounterLoad:
    counter_id: int
    free_at: float
    avg: float


def average_service(conn: sqlite3.Connection, counter_id: int, queue_id: int, default: int) -> float:
    (avg,) = conn.execute(
        "SELECT AVG(duration_seconds) FROM (SELECT duration_seconds FROM service_log "
        "WHERE counter_id = ? AND queue_id = ? ORDER BY id DESC LIMIT ?)",
        (counter_id, queue_id, HISTORY),
    ).fetchone()
    return float(avg) if avg is not None else float(default)


def counter_loads(conn: sqlite3.Connection, queue_id: int) -> list[CounterLoad]:
    """Open counters serving this queue; empty list means no ETA is possible."""
    now = clock.now()
    rows = conn.execute(
        """
        SELECT c.id AS counter_id, q.default_service_seconds AS dflt,
               t.queue_id AS serving_queue, sq.default_service_seconds AS serving_dflt, t.called_at
        FROM counters c
        JOIN counter_queues cq ON cq.counter_id = c.id AND cq.queue_id = :q
        JOIN queues q ON q.id = :q
        LEFT JOIN tickets t ON t.counter_id = c.id AND t.status = 'serving'
        LEFT JOIN queues sq ON sq.id = t.queue_id
        WHERE c.status = 'open'
        ORDER BY c.id
        """,
        {"q": queue_id},
    ).fetchall()
    loads = []
    for r in rows:
        avg = average_service(conn, r["counter_id"], queue_id, r["dflt"])
        free_at = 0.0
        if r["serving_queue"] is not None:
            serving_avg = (
                avg if r["serving_queue"] == queue_id
                else average_service(conn, r["counter_id"], r["serving_queue"], r["serving_dflt"])
            )
            free_at = max(0.0, serving_avg - (now - r["called_at"]))
        loads.append(CounterLoad(r["counter_id"], free_at, avg))
    return loads


class EtaSimulator:
    def __init__(self, loads: list[CounterLoad]):
        self._heap = [(l.free_at, l.counter_id, l.avg) for l in loads]
        heapq.heapify(self._heap)

    @property
    def available(self) -> bool:
        return bool(self._heap)

    def peek(self) -> int:
        return math.ceil(self._heap[0][0])

    def assign_one(self) -> None:
        free_at, cid, avg = heapq.heappop(self._heap)
        heapq.heappush(self._heap, (free_at + avg, cid, avg))


def eta_for_ahead(loads: list[CounterLoad], ahead: int) -> int | None:
    sim = EtaSimulator(loads)
    if not sim.available:
        return None
    for _ in range(ahead):
        sim.assign_one()
    return sim.peek()
