import threading

import pytest

from app import db
from app.services import queues, tickets
from tests.helpers import join, make_counter, make_queue


def test_create_and_list_queues(client):
    q = make_queue(client, "Cardiology", "card")
    assert q["prefix"] == "CARD"
    assert q["default_service_seconds"] == 300
    assert [x["name"] for x in client.get("/queues").json()] == ["Cardiology"]


@pytest.mark.parametrize(
    "body",
    [
        {"name": "", "prefix": "A"},
        {"name": "   ", "prefix": "A"},
        {"name": "X", "prefix": "ABCDE"},
        {"name": "X", "prefix": "A1"},
        {"name": "X", "prefix": ""},
        {"name": "X", "prefix": "A", "default_service_seconds": 0},
        {"name": "X"},
        {"name": "X", "prefix": "A", "extra": 1},
    ],
)
def test_queue_validation_400(client, body):
    r = client.post("/queues", json=body)
    assert r.status_code == 400, r.text
    assert r.json()["error"] == "validation_error"


def test_malformed_json_is_400(client):
    r = client.post("/queues", content="{not json", headers={"content-type": "application/json"})
    assert r.status_code == 400


def test_duplicate_queue_name_and_prefix(client):
    make_queue(client, "General", "A")
    r = client.post("/queues", json={"name": "General", "prefix": "B"})
    assert (r.status_code, r.json()["error"]) == (409, "duplicate_queue_name")
    r = client.post("/queues", json={"name": "Other", "prefix": "a"})
    assert (r.status_code, r.json()["error"]) == (409, "duplicate_queue_prefix")


def test_counter_creation(client):
    q = make_queue(client)
    c = make_counter(client, "Desk 1", [q["id"], q["id"]])
    assert c["status"] == "open" and c["queue_ids"] == [q["id"]]
    assert client.post("/counters", json={"name": "Desk 2", "queue_ids": []}).status_code == 400
    r = client.post("/counters", json={"name": "Desk 2", "queue_ids": [999]})
    assert (r.status_code, r.json()["error"]) == (404, "queue_not_found")
    r = client.post("/counters", json={"name": "Desk 1", "queue_ids": [q["id"]]})
    assert (r.status_code, r.json()["error"]) == (409, "duplicate_counter_name")


def test_counter_patch(client):
    q = make_queue(client)
    c = make_counter(client, "Desk 1", [q["id"]])
    assert client.patch(f"/counters/{c['id']}", json={"status": "closed"}).json()["status"] == "closed"
    assert client.patch(f"/counters/{c['id']}", json={"status": "closed"}).status_code == 200
    assert client.patch(f"/counters/{c['id']}", json={"status": "paused"}).status_code == 400
    assert client.patch("/counters/999", json={"status": "open"}).status_code == 404


def test_join_tokens_and_positions(client):
    q = make_queue(client)
    t1 = join(client, q["id"])
    t2 = join(client, q["id"], customer_ref="bob")
    assert (t1["token"], t1["position"]) == ("A-001", 1)
    assert (t2["token"], t2["position"], t2["status"]) == ("A-002", 2, "waiting")


def test_join_validation(client):
    q = make_queue(client)
    assert client.post("/queues/999/tickets", json={}).status_code == 404
    assert client.post(f"/queues/{q['id']}/tickets", json={"priority": "vip"}).status_code == 400
    assert client.post(f"/queues/{q['id']}/tickets").status_code == 201


def test_duplicate_customer_ref(client):
    q1 = make_queue(client, "One", "A")
    q2 = make_queue(client, "Two", "B")
    join(client, q1["id"], customer_ref="alice")
    r = client.post(f"/queues/{q1['id']}/tickets", json={"customer_ref": "alice"})
    assert (r.status_code, r.json()["error"]) == (409, "duplicate_customer")
    join(client, q2["id"], customer_ref="alice")
    # the failed join must not burn a token number
    assert join(client, q1["id"])["token"] == "A-002"


def test_parallel_joins_unique_sequential(db_path):
    """Required test 1: 30 parallel joins give 30 unique, sequential tokens."""
    setup = db.connect(db_path)
    q = queues.create_queue(setup, "Busy", "Z")
    setup.close()

    results, errors = [], []
    barrier = threading.Barrier(30)

    def worker():
        conn = db.connect(db_path)
        try:
            barrier.wait()
            results.append(tickets.join(conn, q["id"])["token_code"])
        except Exception as e:  # pragma: no cover
            errors.append(e)
        finally:
            conn.close()

    threads = [threading.Thread(target=worker) for _ in range(30)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors
    assert sorted(results) == [f"Z-{i:03d}" for i in range(1, 31)]


def test_list_counters(client):
    assert client.get("/counters").json() == []
    q = make_queue(client)
    c = make_counter(client, "Desk 1", [q["id"]])
    join(client, q["id"])
    client.post(f"/counters/{c['id']}/next")
    got = client.get("/counters").json()
    assert got == [{"id": c["id"], "name": "Desk 1", "status": "open", "queue_ids": [q["id"]], "serving_token": "A-001"}]


def test_ui_and_static_served(client):
    r = client.get("/", follow_redirects=False)
    assert r.headers["location"] == "/ui"
    assert client.get("/ui").status_code == 200
    assert client.get("/docs").status_code == 200
