from tests.helpers import join, make_counter, make_queue


def etas(client, queue_id):
    return {w["token"]: w["eta_seconds"] for w in client.get(f"/queues/{queue_id}/status").json()["waiting"]}


def ticket(client, token):
    r = client.get(f"/tickets/{token}")
    assert r.status_code == 200, r.text
    return r.json()


def test_ticket_details_and_404(client):
    q = make_queue(client)
    make_counter(client, "Desk 1", [q["id"]])
    join(client, q["id"], customer_ref="x")
    t = ticket(client, "a-001")
    assert (t["token"], t["status"], t["position"], t["ahead"], t["eta_seconds"]) == ("A-001", "waiting", 1, 0, 0)
    r = client.get("/tickets/A-999")
    assert (r.status_code, r.json()["error"]) == (404, "ticket_not_found")
    assert client.get("/queues/999/status").status_code == 404


def test_eta_dynamic_updates(client, fake_clock):
    """Required test 4: ETA reacts to a second counter opening, a cancel, and the only counter closing."""
    q = make_queue(client, default_service_seconds=300)
    c1 = make_counter(client, "Desk 1", [q["id"]])
    for _ in range(4):
        join(client, q["id"])
    assert etas(client, q["id"]) == {"A-001": 0, "A-002": 300, "A-003": 600, "A-004": 900}
    assert ticket(client, "A-004")["eta_seconds"] == 900

    # second counter opens: work splits across two counters
    c2 = make_counter(client, "Desk 2", [q["id"]])
    assert etas(client, q["id"]) == {"A-001": 0, "A-002": 0, "A-003": 300, "A-004": 300}

    # a cancellation moves everyone behind it up
    client.post("/tickets/A-002/cancel")
    assert etas(client, q["id"]) == {"A-001": 0, "A-003": 0, "A-004": 300}
    assert ticket(client, "A-004")["position"] == 3

    # closing desk 2 goes back to one counter
    client.patch(f"/counters/{c2['id']}", json={"status": "closed"})
    assert etas(client, q["id"]) == {"A-001": 0, "A-003": 300, "A-004": 600}

    # closing the only counter: no ETA possible
    client.patch(f"/counters/{c1['id']}", json={"status": "closed"})
    status = client.get(f"/queues/{q['id']}/status").json()
    assert status["eta_reason"] == "no_open_counter" and status["open_counters"] == 0
    assert all(w["eta_seconds"] is None for w in status["waiting"])
    t = ticket(client, "A-004")
    assert (t["eta_seconds"], t["eta_reason"]) == (None, "no_open_counter")


def test_eta_counts_remaining_time_of_current_customer(client, fake_clock):
    q = make_queue(client, default_service_seconds=300)
    c = make_counter(client, "Desk 1", [q["id"]])
    join(client, q["id"])
    join(client, q["id"])
    client.post(f"/counters/{c['id']}/next")
    fake_clock.advance(100)
    assert ticket(client, "A-002")["eta_seconds"] == 200
    assert ticket(client, "A-001")["eta_seconds"] == 0
    fake_clock.advance(1000)  # overrunning the average never produces a negative ETA
    assert ticket(client, "A-002")["eta_seconds"] == 0


def test_idle_counter_means_no_wait_even_if_another_is_busy(client, fake_clock):
    q = make_queue(client, default_service_seconds=300)
    c1 = make_counter(client, "Desk 1", [q["id"]])
    join(client, q["id"])
    client.post(f"/counters/{c1['id']}/next")
    make_counter(client, "Desk 2", [q["id"]])
    join(client, q["id"])
    assert ticket(client, "A-002")["eta_seconds"] == 0


def test_eta_uses_service_history_then_default(client, fake_clock):
    q = make_queue(client, default_service_seconds=120)
    c = make_counter(client, "Desk 1", [q["id"]])
    for _ in range(3):
        join(client, q["id"])
    # no history yet: default service time, never a divide-by-zero
    assert etas(client, q["id"])["A-002"] == 120
    client.post(f"/counters/{c['id']}/next")
    fake_clock.advance(60)
    client.post("/tickets/A-001/serve", json={"counter_id": c["id"]})
    assert etas(client, q["id"]) == {"A-002": 0, "A-003": 60}


def test_per_counter_speeds(client, fake_clock):
    q = make_queue(client, default_service_seconds=300)
    fast = make_counter(client, "Fast", [q["id"]])
    slow = make_counter(client, "Slow", [q["id"]])
    for i in range(2):
        join(client, q["id"])
    client.post(f"/counters/{fast['id']}/next")
    client.post(f"/counters/{slow['id']}/next")
    fake_clock.advance(60)
    client.post("/tickets/A-001/serve", json={"counter_id": fast["id"]})
    fake_clock.advance(240)
    client.post("/tickets/A-002/serve", json={"counter_id": slow["id"]})
    # fast avg 60, slow avg 300, both idle: 0, 0, then fast frees at 60, 120, then slow at 300...
    for _ in range(5):
        join(client, q["id"])
    assert list(etas(client, q["id"]).values()) == [0, 0, 60, 120, 180]


def test_priority_ordering(client):
    """Required test 5: emergency before special before normal, FIFO within a priority."""
    q = make_queue(client)
    c = make_counter(client, "Desk 1", [q["id"]])
    for p in ["normal", "special", "emergency", "normal", "emergency", "special"]:
        join(client, q["id"], priority=p)
    expected = ["A-003", "A-005", "A-002", "A-006", "A-001", "A-004"]
    status = client.get(f"/queues/{q['id']}/status").json()
    assert [w["token"] for w in status["waiting"]] == expected
    assert [w["position"] for w in status["waiting"]] == [1, 2, 3, 4, 5, 6]
    assert ticket(client, "A-001")["position"] == 5
    called = []
    for _ in expected:
        tok = client.post(f"/counters/{c['id']}/next").json()["token"]
        called.append(tok)
        client.post(f"/tickets/{tok}/serve", json={"counter_id": c["id"]})
    assert called == expected


def test_status_shape(client):
    q = make_queue(client)
    c = make_counter(client, "Desk 1", [q["id"]])
    for _ in range(3):
        join(client, q["id"])
    client.post(f"/counters/{c['id']}/next")
    client.post("/tickets/A-003/cancel")
    s = client.get(f"/queues/{q['id']}/status").json()
    assert s["queue"] == {"id": q["id"], "name": "General", "prefix": "A"}
    assert s["serving"][0]["token"] == "A-001" and s["serving"][0]["counter_id"] == c["id"]
    assert s["counters"] == [{"id": c["id"], "name": "Desk 1", "status": "open", "serving_token": "A-001"}]
    assert s["counts"] == {"waiting": 1, "serving": 1, "served": 0, "skipped": 0, "cancelled": 1}
