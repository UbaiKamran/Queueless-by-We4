from tests.helpers import join, make_counter, make_queue


def test_delete_empty_queue(client):
    q = make_queue(client)
    r = client.delete(f"/queues/{q['id']}")
    assert (r.status_code, r.json()) == (200, {"deleted": True, "removed_customers": 0})
    assert client.get("/queues").json() == []
    assert client.get(f"/queues/{q['id']}/status").status_code == 404
    assert client.post(f"/queues/{q['id']}/tickets", json={}).status_code == 404


def test_delete_unknown_queue_404(client):
    r = client.delete("/queues/999")
    assert (r.status_code, r.json()["error"]) == (404, "queue_not_found")


def test_delete_removes_waiting_and_serving_customers(client):
    q = make_queue(client)
    other = make_queue(client, "Other", "B")
    c = make_counter(client, "Desk 1", [q["id"], other["id"]])
    join(client, q["id"])
    join(client, q["id"])
    join(client, other["id"])
    client.post(f"/counters/{c['id']}/next")  # A-001 is serving, A-002 waiting
    r = client.delete(f"/queues/{q['id']}")
    assert (r.status_code, r.json()["removed_customers"]) == (200, 2)
    assert client.get("/tickets/A-001").status_code == 404
    assert client.get("/tickets/A-002").status_code == 404
    got = client.get("/counters").json()[0]
    assert (got["serving_token"], got["queue_ids"]) == (None, [other["id"]])
    assert client.get("/tickets/B-001").json()["status"] == "waiting"  # other queue untouched
    assert client.post(f"/counters/{c['id']}/next").json()["token"] == "B-001"  # counter still works


def test_delete_after_tickets_finished_cleans_up(client, fake_clock, conn):
    q = make_queue(client)
    keep = make_queue(client, "Other", "B")
    c = make_counter(client, "Desk 1", [q["id"], keep["id"]])
    join(client, q["id"])
    join(client, keep["id"])
    client.post(f"/counters/{c['id']}/next")
    fake_clock.advance(30)
    client.post("/tickets/A-001/serve", json={"counter_id": c["id"]})
    client.post("/tickets/B-001/cancel")

    assert client.delete(f"/queues/{q['id']}").status_code == 200
    assert client.get("/tickets/A-001").status_code == 404
    assert conn.execute("SELECT COUNT(*) FROM service_log").fetchone()[0] == 0
    assert client.get("/counters").json()[0]["queue_ids"] == [keep["id"]]
    assert client.get("/tickets/B-001").status_code == 200  # other queue untouched


def test_prefix_and_name_reusable_after_delete(client):
    q = make_queue(client)
    client.delete(f"/queues/{q['id']}")
    q2 = make_queue(client)
    assert join(client, q2["id"])["token"] == "A-001"
