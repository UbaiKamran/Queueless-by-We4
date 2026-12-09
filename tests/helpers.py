def make_queue(client, name="General", prefix="A", default_service_seconds=300):
    r = client.post("/queues", json={"name": name, "prefix": prefix, "default_service_seconds": default_service_seconds})
    assert r.status_code == 201, r.text
    return r.json()


def make_counter(client, name, queue_ids):
    r = client.post("/counters", json={"name": name, "queue_ids": queue_ids})
    assert r.status_code == 201, r.text
    return r.json()


def join(client, queue_id, **body):
    r = client.post(f"/queues/{queue_id}/tickets", json=body)
    assert r.status_code == 201, r.text
    return r.json()
