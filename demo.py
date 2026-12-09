"""QueueLess walkthrough against a running server.

    python -m uvicorn app.main:app          (terminal 1)
    python demo.py [base_url]               (terminal 2, default http://127.0.0.1:8000)

Safe to run repeatedly against the same database: it picks queue prefixes that are not in use yet.
"""
import string
import sys
import time
import uuid

import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
api = httpx.Client(base_url=BASE, timeout=10)
RUN = uuid.uuid4().hex[:4]


def call(method: str, path: str, expect: int | None = None, **kw) -> dict:
    r = api.request(method, path, **kw)
    if expect is not None and r.status_code != expect:
        sys.exit(f"{method} {path} -> {r.status_code} (expected {expect}): {r.text}")
    return r.json()


def step(title: str) -> None:
    print(f"\n=== {title} ===")


def fmt_eta(s: int | None) -> str:
    return "n/a (no open counter)" if s is None else f"{s // 60}m{s % 60:02d}s"


def show(queue: dict) -> None:
    s = call("GET", f"/queues/{queue['id']}/status", 200)
    c = s["counts"]
    print(f"[{s['queue']['name']}] open counters: {s['open_counters']} | waiting {c['waiting']}, serving "
          f"{c['serving']}, served {c['served']}, skipped {c['skipped']}, cancelled {c['cancelled']}")
    for x in s["serving"]:
        print(f"   serving  {x['token']:<8} at counter {x['counter_id']}")
    for w in s["waiting"]:
        print(f"   #{w['position']:<2} {w['token']:<8} {w['priority']:<9} ETA {fmt_eta(w['eta_seconds'])}")


def free_prefixes(n: int) -> list[str]:
    used = {q["prefix"] for q in call("GET", "/queues", 200)}
    free = [a + b for a in string.ascii_uppercase for b in ("", *string.ascii_uppercase) if a + b not in used]
    return free[:n]


def main() -> None:
    try:
        call("GET", "/health", 200)
    except httpx.ConnectError:
        sys.exit(f"No server at {BASE}. Start it with: python -m uvicorn app.main:app")

    step("1. Create two service queues")
    pa, pl = free_prefixes(2)
    accounts = call("POST", "/queues", 201, json={"name": f"Accounts {RUN}", "prefix": pa, "default_service_seconds": 240})
    loans = call("POST", "/queues", 201, json={"name": f"Loans {RUN}", "prefix": pl, "default_service_seconds": 600})
    print(f"Accounts -> prefix {accounts['prefix']}, avg 4 min | Loans -> prefix {loans['prefix']}, avg 10 min")

    step("2. Create three counters (Desk 2 serves both queues)")
    d1 = call("POST", "/counters", 201, json={"name": f"Desk 1 {RUN}", "queue_ids": [accounts["id"]]})
    d2 = call("POST", "/counters", 201, json={"name": f"Desk 2 {RUN}", "queue_ids": [accounts["id"], loans["id"]]})
    d3 = call("POST", "/counters", 201, json={"name": f"Desk 3 {RUN}", "queue_ids": [loans["id"]]})
    call("PATCH", f"/counters/{d3['id']}", 200, json={"status": "closed"})
    print(f"Desk 1 (id {d1['id']}): Accounts | Desk 2 (id {d2['id']}): Accounts + Loans | Desk 3 (id {d3['id']}): Loans, closed for now")

    step("3. Customers join (one emergency)")
    acc = [call("POST", f"/queues/{accounts['id']}/tickets", 201, json={"customer_ref": f"cust-{i}"}) for i in range(1, 5)]
    emergency = call("POST", f"/queues/{accounts['id']}/tickets", 201, json={"customer_ref": "cust-er", "priority": "emergency"})
    ln = [call("POST", f"/queues/{loans['id']}/tickets", 201, json={"customer_ref": f"loan-{i}"}) for i in range(1, 4)]
    print(f"Issued {', '.join(t['token'] for t in acc)}, {emergency['token']} (emergency, jumps to position "
          f"{emergency['position']}), {', '.join(t['token'] for t in ln)}")
    dup = api.post(f"/queues/{accounts['id']}/tickets", json={"customer_ref": "cust-1"})
    print(f"cust-1 tries to join Accounts again -> {dup.status_code} {dup.json()['error']}")
    show(accounts)
    show(loans)

    step("4. Desk 1 and Desk 2 call their next customers")
    t1 = call("POST", f"/counters/{d1['id']}/next", 200)
    t2 = call("POST", f"/counters/{d2['id']}/next", 200)
    print(f"Desk 1 calls {t1['token']} (emergency first), Desk 2 calls {t2['token']}")
    busy = api.post(f"/counters/{d1['id']}/next")
    print(f"Desk 1 calls again while busy -> {busy.status_code} {busy.json()['error']}")
    show(accounts)

    step("5. Desk 2 closes mid-service: its customer goes back to their original place")
    call("PATCH", f"/counters/{d2['id']}", 200, json={"status": "closed"})
    back = call("GET", f"/tickets/{t2['token']}", 200)
    print(f"{back['token']} is {back['status']} again at position {back['position']}, ETA {fmt_eta(back['eta_seconds'])}")
    show(accounts)
    print("Loans now has no open counter:")
    show(loans)

    step("6. Desk 3 opens for Loans")
    call("PATCH", f"/counters/{d3['id']}", 200, json={"status": "open"})
    show(loans)
    t3 = call("POST", f"/counters/{d3['id']}/next", 200)
    print(f"Desk 3 calls {t3['token']}")

    step("7. Serve, skip, cancel")
    time.sleep(2)
    served = call("POST", f"/tickets/{t1['token']}/serve", 200, json={"counter_id": d1["id"]})
    print(f"Desk 1 serves {served['token']} -> {served['status']}")
    wrong = api.post(f"/tickets/{t3['token']}/serve", json={"counter_id": d1["id"]})
    print(f"Desk 1 tries to serve Desk 3's {t3['token']} -> {wrong.status_code} {wrong.json()['error']}")
    again = api.post(f"/tickets/{t1['token']}/serve", json={"counter_id": d1["id"]})
    print(f"Serve {t1['token']} a second time -> {again.status_code} {again.json()['error']}")
    skipped = call("POST", f"/tickets/{t3['token']}/skip", 200, json={"counter_id": d3["id"]})
    print(f"Desk 3 marks {skipped['token']} as no-show -> {skipped['status']}")
    cancelled = call("POST", f"/tickets/{acc[3]['token']}/cancel", 200)
    print(f"{cancelled['token']} cancels while waiting -> {cancelled['status']}")
    print("(Desk 1 now has real service history, so its ETAs use the measured average instead of the default.)")
    show(accounts)
    show(loans)

    step("8. Token lookup is case-insensitive")
    t = call("GET", f"/tickets/{acc[2]['token'].lower()}", 200)
    print(f"GET /tickets/{acc[2]['token'].lower()} -> {t['token']} {t['status']}, position {t['position']}, "
          f"ETA {fmt_eta(t['eta_seconds'])}")
    print("\nDemo complete.")


if __name__ == "__main__":
    main()
