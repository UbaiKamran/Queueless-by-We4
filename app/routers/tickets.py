import sqlite3

from fastapi import APIRouter, Depends

from app.db import get_conn
from app.schemas import CounterAction, TicketOut
from app.services import tickets, views

router = APIRouter(tags=["tickets"])


@router.post(
    "/counters/{counter_id}/next",
    response_model=TicketOut,
    tags=["counters"],
    summary="Call the next eligible customer (highest priority, then first come) from this counter's queues",
)
def call_next(counter_id: int, conn: sqlite3.Connection = Depends(get_conn)):
    return views.ticket_view(conn, tickets.call_next(conn, counter_id))


@router.post("/tickets/{token}/serve", response_model=TicketOut, summary="Mark the ticket served (by the counter serving it)")
def serve(token: str, body: CounterAction, conn: sqlite3.Connection = Depends(get_conn)):
    return views.ticket_view(conn, tickets.serve(conn, token, body.counter_id))


@router.post("/tickets/{token}/skip", response_model=TicketOut, summary="Mark the ticket skipped / no-show (by the counter serving it)")
def skip(token: str, body: CounterAction, conn: sqlite3.Connection = Depends(get_conn)):
    return views.ticket_view(conn, tickets.skip(conn, token, body.counter_id))


@router.post("/tickets/{token}/cancel", response_model=TicketOut, summary="Cancel a waiting or serving ticket")
def cancel(token: str, conn: sqlite3.Connection = Depends(get_conn)):
    return views.ticket_view(conn, tickets.cancel(conn, token))


@router.get("/tickets/{token}", response_model=TicketOut, summary="Token details: status, position, ETA, counter")
def get_ticket(token: str, conn: sqlite3.Connection = Depends(get_conn)):
    return views.ticket_view(conn, tickets.get_ticket_row(conn, token))
