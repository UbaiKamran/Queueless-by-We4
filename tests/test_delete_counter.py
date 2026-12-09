from tests.helpers import join, make_counter, make_queue


def test_delete_idle_counter(client):
    q = make_queue(client)
    c = make_counter(client, "Desk 1", [q["id"]])
    assert client.delete(f"/counters/{c['id']}").json() == {"deleted": True, "removed_customers": 0}
    assert client.get("/counters").json() == []
    assert client.post(f"/counters/{c['id']}/next").status_code == 404
    assert client.patch(f"/counters/{c['id']}", json={"status": "closed"}).status_code == 404
    make_counter(client, "Desk 1", [q["id"]])  # name is free again


def test_delete_unknown_counter_404(client):
    r = client.delete("/counters/999")
    assert (r.status_code, r.json()["error"]) == (404, "counter_not_found")


def test_delete_removes_the_customer_being_served(client):
    q = make_queue(client)
    c = make_counter(client, "Desk 1", [q["id"]])
    join(client, q["id"])
    join(client, q["id"])
    client.post(f"/counters/{c['id']}/next")  # A-001 serving
    r = client.delete(f"/counters/{c['id']}")
    assert (r.status_code, r.json()["removed_customers"]) == (200, 1)
    assert client.get("/tickets/A-001").status_code == 404
    t = client.get("/tickets/A-002").json()  # waiting customers are not affected
    assert (t["status"], t["eta_reason"]) == ("waiting", "no_open_counter")
    assert client.get(f"/queues/{q['id']}/status").json()["counts"]["serving"] == 0


def test_finished_tickets_survive_and_eta_ignores_deleted_counter(client, fake_clock, conn):
    q = make_queue(client, default_service_seconds=300)
    keep = make_counter(client, "Keep", [q["id"]])
    gone = make_counter(client, "Gone", [q["id"]])
    for _ in range(3):
        join(client, q["id"])
    client.post(f"/counters/{gone['id']}/next")
    fake_clock.advance(10)
    client.post("/tickets/A-001/serve", json={"counter_id": gone["id"]})

    assert client.delete(f"/counters/{gone['id']}").status_code == 200
    done = client.get("/tickets/A-001").json()
    assert (done["status"], done["counter_id"]) == ("served", None)
    assert conn.execute("SELECT COUNT(*) FROM service_log").fetchone()[0] == 0
    # only the remaining counter counts: A-003 waits behind A-002 on one desk
    assert client.get("/tickets/A-003").json()["eta_seconds"] == 300
    assert client.post(f"/counters/{keep['id']}/next").json()["token"] == "A-002"
