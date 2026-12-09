import sqlite3

from fastapi import APIRouter, Depends

from app.db import get_conn
from app.schemas import QueueCreate, QueueOut, QueueStatusOut, TicketCreate, TicketOut
from app.services import queues, tickets, views

router = APIRouter(tags=["queues"])


@router.post("/queues", status_code=201, response_model=QueueOut, summary="Create a service queue")
def create_queue(body: QueueCreate, conn: sqlite3.Connection = Depends(get_conn)):
    return queues.create_queue(conn, body.name, body.prefix, body.default_service_seconds)


@router.get("/queues", response_model=list[QueueOut], summary="List all queues")
def list_queues(conn: sqlite3.Connection = Depends(get_conn)):
    return queues.list_queues(conn)


@router.delete(
    "/queues/{queue_id}",
    summary="Delete a queue; every customer in it (waiting, serving, finished) is deleted with it",
)
def delete_queue(queue_id: int, conn: sqlite3.Connection = Depends(get_conn)):
    return {"deleted": True, "removed_customers": queues.delete_queue(conn, queue_id)}


@router.post(
    "/queues/{queue_id}/tickets",
    status_code=201,
    response_model=TicketOut,
    summary="Join a queue: issues a unique token with position and ETA",
)
def join_queue(queue_id: int, body: TicketCreate | None = None, conn: sqlite3.Connection = Depends(get_conn)):
    body = body or TicketCreate()
    t = tickets.join(conn, queue_id, body.customer_ref, body.priority)
    return views.ticket_view(conn, t)


@router.get(
    "/queues/{queue_id}/status",
    response_model=QueueStatusOut,
    summary="Live queue status: waiting list with positions and ETAs, serving, counters, counts",
)
def queue_status(queue_id: int, conn: sqlite3.Connection = Depends(get_conn)):
    return views.queue_status(conn, queue_id)
