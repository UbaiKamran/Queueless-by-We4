import threading

from app import db
from app.errors import ApiError
from app.services import counters, queues, tickets
from tests.helpers import join, make_counter, make_queue


def _next(client, counter_id):
    return client.post(f"/counters/{counter_id}/next")


def test_call_serve_flow_and_service_log(client, fake_clock, conn):
    q = make_queue(client)
    c = make_counter(client, "Desk 1", [q["id"]])
    join(client, q["id"])
    r = _next(client, c["id"])
    assert r.status_code == 200
    assert (r.json()["token"], r.json()["status"], r.json()["counter_id"]) == ("A-001", "serving", c["id"])
    fake_clock.advance(120)
    r = client.post("/tickets/a-001/serve", json={"counter_id": c["id"]})
    assert r.status_code == 200 and r.json()["status"] == "served"
    assert conn.execute("SELECT duration_seconds FROM service_log").fetchone()[0] == 120


def test_parallel_call_next_one_winner(db_path):
    """Required test 2: 5 counters call next at once with 1 waiting ticket; exactly one wins."""
    setup = db.connect(db_path)
    q = queues.create_queue(setup, "Q", "Q")
    ids = [counters.create_counter(setup, f"C{i}", [q["id"]])["id"] for i in range(5)]
    tickets.join(setup, q["id"])
    setup.close()

    wins, misses, other = [], [], []
    barrier = threading.Barrier(5)

    def worker(cid):
        conn = db.connect(db_path)
        try:
            barrier.wait()
            wins.append(tickets.call_next(conn, cid)["token_code"])
        except ApiError as e:
            (misses if e.code == "no_waiting_customers" else other).append(e.code)
        except Exception as e:  # pragma: no cover
            other.append(repr(e))
        finally:
            conn.close()

    threads = [threading.Thread(target=worker, args=(cid,)) for cid in ids]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert wins == ["Q-001"]
    assert len(misses) == 4 and not other
    check = db.connect(db_path)
    assert check.execute("SELECT COUNT(*) FROM tickets WHERE status = 'serving'").fetchone()[0] == 1
    check.close()


def test_double_serve_and_double_cancel_409(client):
    """Required test 3."""
    q = make_queue(client)
    c = make_counter(client, "Desk 1", [q["id"]])
    join(client, q["id"])
    join(client, q["id"])
    _next(client, c["id"])
    assert client.post("/tickets/A-001/serve", json={"counter_id": c["id"]}).status_code == 200
    r = client.post("/tickets/A-001/serve", json={"counter_id": c["id"]})
    assert (r.status_code, r.json()["error"]) == (409, "invalid_state")
    assert client.post("/tickets/A-001/skip", json={"counter_id": c["id"]}).status_code == 409
    assert client.post("/tickets/A-001/cancel").status_code == 409

    assert client.post("/tickets/A-002/cancel").status_code == 200
    r = client.post("/tickets/A-002/cancel")
    assert (r.status_code, r.json()["error"]) == (409, "invalid_state")


def test_serve_waiting_ticket_409(client):
    q = make_queue(client)
    c = make_counter(client, "Desk 1", [q["id"]])
    join(client, q["id"])
    r = client.post("/tickets/A-001/serve", json={"counter_id": c["id"]})
    assert (r.status_code, r.json()["error"]) == (409, "invalid_state")


def test_cancel_while_serving_frees_counter(client):
    q = make_queue(client)
    c = make_counter(client, "Desk 1", [q["id"]])
    join(client, q["id"])
    join(client, q["id"])
    _next(client, c["id"])
    assert client.post("/tickets/A-001/cancel").json()["status"] == "cancelled"
    assert _next(client, c["id"]).json()["token"] == "A-002"


def test_skip(client):
    q = make_queue(client)
    c = make_counter(client, "Desk 1", [q["id"]])
    join(client, q["id"], customer_ref="sam")
    _next(client, c["id"])
    assert client.post("/tickets/A-001/skip", json={"counter_id": c["id"]}).json()["status"] == "skipped"
    # a skipped customer may rejoin
    assert join(client, q["id"], customer_ref="sam")["token"] == "A-002"


def test_wrong_counter_409(client):
    q = make_queue(client)
    c1 = make_counter(client, "Desk 1", [q["id"]])
    c2 = make_counter(client, "Desk 2", [q["id"]])
    join(client, q["id"])
    _next(client, c1["id"])
    r = client.post("/tickets/A-001/serve", json={"counter_id": c2["id"]})
    assert (r.status_code, r.json()["error"]) == (409, "wrong_counter")
    r = client.post("/tickets/A-001/serve", json={"counter_id": 999})
    assert (r.status_code, r.json()["error"]) == (404, "counter_not_found")
    assert client.post("/tickets/A-999/serve", json={"counter_id": c1["id"]}).status_code == 404
    assert client.post("/tickets/A-999/cancel").status_code == 404
    assert client.post("/tickets/A-001/serve", json={}).status_code == 400


def test_empty_busy_closed_counter(client):
    q = make_queue(client)
    c = make_counter(client, "Desk 1", [q["id"]])
    r = _next(client, c["id"])
    assert (r.status_code, r.json()["error"]) == (404, "no_waiting_customers")
    join(client, q["id"])
    join(client, q["id"])
    _next(client, c["id"])
    r = _next(client, c["id"])
    assert (r.status_code, r.json()["error"]) == (409, "counter_busy")
    client.patch(f"/counters/{c['id']}", json={"status": "closed"})
    r = _next(client, c["id"])
    assert (r.status_code, r.json()["error"]) == (409, "counter_closed")
    assert _next(client, 999).status_code == 404


def test_counter_only_calls_its_own_queues(client):
    qa = make_queue(client, "A", "A")
    qb = make_queue(client, "B", "B")
    c = make_counter(client, "Desk A", [qa["id"]])
    join(client, qb["id"])
    assert _next(client, c["id"]).status_code == 404


def test_close_while_serving_restores_original_position(client):
    """Required test 6."""
    q = make_queue(client)
    c = make_counter(client, "Desk 1", [q["id"]])
    for _ in range(3):
        join(client, q["id"])
    assert _next(client, c["id"]).json()["token"] == "A-001"
    join(client, q["id"])  # A-004 arrives while A-001 is at the counter

    r = client.patch(f"/counters/{c['id']}", json={"status": "closed"})
    assert r.json()["serving_token"] is None

    from app.services import views
    conn = db.connect()
    try:
        positions = {
            tok: views.ticket_view(conn, tickets.get_ticket_row(conn, tok))["position"]
            for tok in ["A-001", "A-002", "A-003", "A-004"]
        }
        row = tickets.get_ticket_row(conn, "A-001")
    finally:
        conn.close()
    assert positions == {"A-001": 1, "A-002": 2, "A-003": 3, "A-004": 4}
    assert (row["status"], row["counter_id"], row["called_at"]) == ("waiting", None, None)

    client.patch(f"/counters/{c['id']}", json={"status": "open"})
    assert _next(client, c["id"]).json()["token"] == "A-001"
