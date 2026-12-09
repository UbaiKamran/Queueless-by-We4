import sqlite3

from fastapi import APIRouter, Depends

from app.db import get_conn
from app.schemas import CounterCreate, CounterOut, CounterPatch
from app.services import counters

router = APIRouter(tags=["counters"])


@router.post("/counters", status_code=201, response_model=CounterOut, summary="Create a counter serving one or more queues")
def create_counter(body: CounterCreate, conn: sqlite3.Connection = Depends(get_conn)):
    return counters.create_counter(conn, body.name, body.queue_ids)


@router.patch(
    "/counters/{counter_id}",
    response_model=CounterOut,
    summary="Open or close a counter (closing returns its current customer to the queue)",
)
def patch_counter(counter_id: int, body: CounterPatch, conn: sqlite3.Connection = Depends(get_conn)):
    return counters.set_status(conn, counter_id, body.status)


@router.get("/counters", response_model=list[CounterOut], summary="List all counters with status and current ticket")
def list_counters(conn: sqlite3.Connection = Depends(get_conn)):
    return counters.list_counters(conn)


@router.delete(
    "/counters/{counter_id}",
    summary="Delete a counter; the customer it is serving (if any) is deleted with it",
)
def delete_counter(counter_id: int, conn: sqlite3.Connection = Depends(get_conn)):
    return {"deleted": True, "removed_customers": counters.delete_counter(conn, counter_id)}
