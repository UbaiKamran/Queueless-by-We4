# QueueLess

A backend for digital queues in hospitals, banks and universities. It issues unique tokens,
lets several counters call the next eligible customer, tracks every ticket through a strict
state machine, and estimates each customer's wait from the people ahead of them and how fast
each open counter actually works.

Stack: Python 3.11+, FastAPI, SQLite (stdlib `sqlite3`, no ORM), Pydantic v2, pytest.
Interactive API docs (Swagger) are at `/docs` once the server is running.

## Problem and approach

The brief has three hard parts. I built each one into the data layer so the API stays thin:

1. **Tokens must never collide**, even when many people join at once.
   Each queue stores a `next_number`. Joining reads it, inserts the ticket and increments it in
   one `BEGIN IMMEDIATE` transaction, and `UNIQUE(queue_id, number)` and `UNIQUE(token_code)` act
   as backstops. Tokens look like `A-001`, so they are readable and sortable.
2. **A customer must never be processed twice.** Every state change is one conditional
   `UPDATE ... WHERE status = <expected>`; if it touches 0 rows the request gets `409`. Two
   counters cannot call the same person, and a ticket cannot be served twice or served after it
   was cancelled.
3. **Wait times must stay correct as things change.** Position and ETA are never stored. They
   are computed from the current rows on every read, so a cancellation, a counter opening or
   closing, or a finished service is reflected in the next response without any update logic.

## Design decisions and trade-offs

**Concurrency lives in SQL.** One connection per request, WAL mode, `busy_timeout=5000`, and
every write inside `BEGIN IMMEDIATE`. In SQLite that already serializes writers; the conditional
`UPDATE` is defense in depth and is the same pattern that works on Postgres with no locking code.
Two tests prove it from real threads, each with its own connection on a file database: 30
simultaneous joins give `001..030` with no gaps or duplicates, and 5 counters racing for 1
waiting customer give exactly one winner and four clean `404`s.

**State machine.**

```
waiting --call next--> serving --serve--> served
   |                      |-----skip----> skipped
   |                      |----cancel---> cancelled
   |----cancel----------> cancelled
serving --counter closes--> waiting   (same id, same priority, so same place in line)
```
`served`, `skipped` and `cancelled` are terminal. Serve and skip must come from the counter that
called the ticket (`409 wrong_counter` otherwise).

**Ordering** is `ORDER BY priority DESC, id ASC` everywhere. Ids grow with arrival, so this is
FIFO within a priority, and a ticket sent back by a closing counter automatically returns to its
original place without storing anything extra.

**ETA: a small simulation instead of a single division.** For each open counter serving the
queue I know when it will be free (the remaining time of its current customer, or 0 if idle) and
its own average service time (mean of its last 10 services for this queue, falling back to the
queue's `default_service_seconds`). Customers ahead are handed, in order, to whichever counter
frees up first; your ETA is when the next counter frees up after that. Examples:

| Situation | ETA |
|---|---|
| 1 idle counter, avg 5 min, 2 people ahead | 10 min |
| 2 idle counters, 4 people ahead | 10 min |
| 1 idle counter + 1 busy counter, nobody ahead | 0 (the idle counter takes you) |
| Fast desk (1 min) + slow desk (5 min), both idle, 4 ahead | 3 min (the fast desk handles most) |
| No open counter | `null` with `eta_reason: "no_open_counter"` |

The simpler formula `(ahead x average) / counters` gets rows 3 and 4 wrong: it reports a wait
when a desk is free, and it ignores that counters work at different speeds. The simulation costs
O(n log k) and `/queues/{id}/status` builds it once per request and walks the waiting list, so
there are no per-ticket queries.

**Why compute on read.** Stored positions go stale whenever anything changes, and keeping them in
sync means rewriting many rows on every event, which is exactly where race conditions creep in.
Computing on read is always consistent, and with the index on
`(queue_id, status, priority DESC, id)` it is cheap at queue sizes found in a branch or clinic.

**Known limits of the ETA.** It assumes steady service times. A counter that serves several
queues is treated as fully available to each of them. Priority customers who arrive later can
still push your ETA back; the estimate is for the queue as it is now.

## Schema

```
queues(id, name UNIQUE, prefix UNIQUE, next_number, default_service_seconds)
counters(id, name UNIQUE, status 'open'|'closed')
counter_queues(counter_id, queue_id)                 -- many-to-many
tickets(id, queue_id, number, token_code UNIQUE, customer_ref, priority 0|1|2,
        status, counter_id, created_at, called_at, completed_at, UNIQUE(queue_id, number))
  UNIQUE INDEX (queue_id, customer_ref) WHERE status IN ('waiting','serving')
  INDEX (queue_id, status, priority DESC, id)
service_log(id, ticket_id, queue_id, counter_id, duration_seconds)
```
The partial unique index enforces "one active ticket per customer per queue" in the database
itself. Timestamps are epoch seconds from `app/clock.py`, which tests replace with a fake clock.

Code layout: `app/routers/` (thin HTTP layer), `app/services/` (all logic, takes a connection),
`app/db.py` (connections and transactions), `app/errors.py` (uniform error JSON).
Planning documents are in [.claude/](.claude/) (REQUIREMENTS, DESIGN, PLAN).

## Run

Windows (PowerShell):
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload
```
macOS / Linux:
```bash
python3 -m venv .venv && source .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload
```
Open http://127.0.0.1:8000/docs. The database file is `queueless.db` in the working folder;
set the `QUEUELESS_DB` environment variable to use another path.

Walkthrough script (with the server running, in a second terminal):
```
python demo.py
```
It creates 2 queues and 3 counters, issues tickets including an emergency one, calls, serves,
skips and cancels, closes a counter mid-service, and prints the waiting list with ETAs at each
step. It can be run repeatedly against the same database. `API_EXAMPLES.md` has the same flow as
curl commands.

## Frontend

A small browser UI (plain HTML/CSS/JS, no build step, works offline) is served by the same
server at **http://127.0.0.1:8000/ui** (`/` redirects there; Swagger is still at `/docs`).
It only calls the public API; no backend logic lives in the UI.

| Tab | What it does |
|---|---|
| Customer | Pick a queue, optional name, priority, then **Get Token**. Shows the big token, position and ETA ("about 12 min", or "No counter open"). A box tracks any token live (refreshes every 2 s). |
| Staff | Pick a counter. **Call Next**, **Done** (serve), **Skip**, **Cancel** act on its current ticket; Open/Close toggle; shows the current customer and the next waiting tickets. |
| Display Board | Dark, large-text screen for a wall display: "Now Serving" (token and counter) and the next 5 waiting per queue. Polls every 2 s. |
| Setup | Create a queue or a counter, delete a queue or counter (two-click confirm), or **Load demo data** (2 queues, 3 counters, a few tickets; safe to click repeatedly). |

The Staff tab uses one read-only addition to the API, `GET /counters`, to list counters.
Files: `app/static/index.html`, `style.css`, `app.js`.

## Test

```
python -m pytest -q
```
49 tests. The ones required by the brief:

| Test | File |
|---|---|
| 30 parallel joins give 30 unique, sequential tokens | `tests/test_phase2.py::test_parallel_joins_unique_sequential` |
| 5 counters race for 1 ticket: exactly one wins | `tests/test_phase3.py::test_parallel_call_next_one_winner` |
| Double serve and double cancel return 409 | `tests/test_phase3.py::test_double_serve_and_double_cancel_409` |
| ETA reacts to a second counter, a cancel, the only counter closing | `tests/test_phase4.py::test_eta_dynamic_updates` |
| Emergency > special > normal, FIFO within a priority | `tests/test_phase4.py::test_priority_ordering` |
| Counter closed while serving returns the ticket to its original place | `tests/test_phase3.py::test_close_while_serving_restores_original_position` |

The concurrency tests call the service layer from real threads, each with its own connection on a
temporary file database, rather than going through the single-threaded test client.

## API

| Method | Path | Purpose |
|---|---|---|
| POST | /queues | Create a queue (`name`, `prefix` 1-4 letters, optional `default_service_seconds`) |
| GET | /queues | List queues |
| DELETE | /queues/{id} | Delete a queue and every customer in it (returns `removed_customers`) |
| POST | /counters | Create a counter (`name`, `queue_ids`); starts open |
| DELETE | /counters/{id} | Delete a counter and the customer it is serving (returns `removed_customers`) |
| PATCH | /counters/{id} | `{"status": "open" \| "closed"}` |
| POST | /queues/{id}/tickets | Join (`customer_ref`, `priority` optional); returns token, position, ETA |
| POST | /counters/{id}/next | Call the next eligible customer |
| POST | /tickets/{token}/serve | `{"counter_id": n}` mark served |
| POST | /tickets/{token}/skip | `{"counter_id": n}` mark no-show |
| POST | /tickets/{token}/cancel | Cancel a waiting or serving ticket |
| GET | /tickets/{token} | Status, position, ETA, counter |
| GET | /queues/{id}/status | Waiting list with positions and ETAs, serving, counters, counts |

Every error has the shape `{"error": "<code>", "message": "<text>"}`.

## Edge cases handled

| Case | Result |
|---|---|
| Counter already serving calls next | 409 `counter_busy` |
| Nobody waiting in the counter's queues | 404 `no_waiting_customers` |
| Closed counter calls next | 409 `counter_closed` |
| Serve/skip/cancel a ticket that is already served, skipped or cancelled | 409 `invalid_state` |
| Serve/skip a ticket that is still waiting | 409 `invalid_state` |
| Serve/skip from a counter that did not call the ticket | 409 `wrong_counter` |
| Same `customer_ref` twice in a queue while active | 409 `duplicate_customer` (a failed join does not use up a token number) |
| Same customer in a different queue, or rejoining after served/skipped/cancelled | allowed |
| Counter closed while serving | ticket returns to `waiting` in its original position |
| Counter closes or opens | every ETA in its queues changes on the next read |
| No open counter for a queue | `eta_seconds: null`, `eta_reason: "no_open_counter"` |
| No service history yet | queue's default service time (never divides by zero) |
| Customer takes longer than average | remaining time floors at 0, never negative |
| A counter only calls from its own queues | enforced in the call-next query |
| Unknown queue, counter or token | 404 `queue_not_found` / `counter_not_found` / `ticket_not_found` |
| Empty name, bad prefix, invalid priority, empty `queue_ids`, unknown fields, malformed JSON | 400 `validation_error` |
| Duplicate queue name or prefix, duplicate counter name | 409 with a specific code |
| Lowercase token in a URL (`a-001`) | accepted, normalized to uppercase |
| Setting a counter to the status it already has | no-op, 200 |
| Deleting a queue that still has waiting or serving customers | They are deleted with it; the response says how many |
| Deleting a counter that is serving someone | That customer is deleted with it (close the counter first if you want them returned to the queue) |

## Assumptions

- Prefixes are stored in uppercase (`card` becomes `CARD`). Numbers are padded to 3 digits and
  keep growing past 999 (`A-1000`); they never reset.
- Any client can cancel a ticket; serve and skip need the counter that called it. There is no
  authentication, per the brief's scope.
- Cancelling a ticket that is being served frees the counter but does not add to the service
  history, and neither does a skip, so no-shows do not distort averages.
- Priorities are strict: an emergency always goes first. This can starve normal customers under
  constant emergencies (see aging below).
- Counters are tied to queues when created; reassigning queues was out of scope. Deleting a queue removes it from its counters, and a counter left with no queues simply has nothing to call.
- Deleting a counter also removes its service history; tickets it finished stay but show no counter.
- Deleting a queue deletes all its tickets (waiting, serving and finished) and service history. Deleting a counter deletes the customer it is serving. Both happen in one transaction.
- One SQLite file is enough for a single site. If SQLite is busy for more than 5 seconds the API
  returns 503 `database_busy` rather than a 500.

## What I would add next

- Real-time updates (Server-Sent Events or WebSockets) pushing status changes to display boards.
- Recall: bring a skipped customer back to the front within a grace period.
- Aging for priorities so long-waiting normal customers are eventually promoted.
- Weighting the ETA for counters shared across queues, and using recent percentiles instead of a
  plain mean.
- Authentication for counter staff, and Postgres for multi-site deployments (the conditional
  UPDATE pattern carries over unchanged).
