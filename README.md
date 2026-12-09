# QueueLess

A digital queue system for hospitals, banks and universities. Customers get a unique token
instead of standing in line, staff call the next customer from their counter, and everyone
sees a live estimate of how long the wait will be.

Built with Python, FastAPI and SQLite. It includes a REST API (with Swagger docs) and a
small web UI, with no build step and no internet needed.

## Features

- **Multiple queues**, each with its own prefix, so tokens look like `A-001`, `L-014`.
- **Multiple counters**; each counter serves one or more queues and only calls from those.
- **Unique tokens**, even when many people join at the same moment.
- **Serve, skip (no-show) or cancel** a customer; duplicate processing is impossible.
- **Wait-time estimates** based on the people ahead and each counter's real average service time.
- **Live updates:** positions and estimates change when customers or counters change state.
- **Priority:** emergency, then special, then normal; first come first served within each.
- **Web UI:** customer, staff, wall display board and setup screens.
- **Swagger docs** at `/docs`, and data saved in a SQLite database.

## Quick start

Requires **Python 3.11 or newer**. Run these in a terminal from the project folder.

**Windows (PowerShell)**
```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m uvicorn app.main:app --reload
```

**macOS / Linux**
```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m uvicorn app.main:app --reload
```

Then open:

| URL | What |
|---|---|
| http://127.0.0.1:8000/ | Web UI (redirects to `/ui`) |
| http://127.0.0.1:8000/docs | Swagger API docs, with a "Try it out" button on every endpoint |

The virtual environment and install steps are needed only the first time. After that, only
the last command is needed. Stop the server with `Ctrl+C`.

**Port 8000 already in use?** Add `--port 8001` to the last command and use that port in the URLs.

**Database:** saved to `queueless.db` in the project folder. Delete that file to start fresh,
or set the `QUEUELESS_DB` environment variable to use another path.

## Deploying to Vercel (demo only)

The repo includes `index.py` and `vercel.json`, so Vercel can run it. Upload those two files
along with `app/` and `requirements.txt` (the file must be named exactly `requirements.txt`).
On Vercel the database lives in the temporary folder, so **data can disappear** when the
function restarts, and separate instances do not share data. That is fine for a quick demo,
but for real use run it on a normal server or switch to a hosted database (Postgres). For
judging, running locally with the steps above is the most reliable.

## Try it in 30 seconds

1. Start the server and open http://127.0.0.1:8000/.
2. Go to the **Setup** tab and click **Load demo data**.
3. In **Customer**, pick a queue and click **Get Token**.
4. In **Staff**, pick a counter and click **Call Next**, then **Done**.
5. Open **Display Board** to see what a waiting-room screen would show.

Or run a scripted walkthrough that prints each step (server must be running; use a second terminal):

```powershell
.\.venv\Scripts\python demo.py
```

## Web UI

| Tab | What it does |
|---|---|
| **Customer** | Pick a queue, optional name and priority, then **Get Token**. Shows the token, position and estimated wait. A "Track a token" box follows any token live. |
| **Staff** | Pick a counter. **Call Next**, then **Done**, **Skip** or **Cancel** for the current customer. Open or close the counter. Shows the next customers in line. |
| **Display Board** | Dark, large-text screen: who is being served at which counter, and the next 5 tokens per queue. Refreshes every 2 seconds. |
| **Setup** | Create queues and counters, delete them (two-click confirm), or **Load demo data**. |

## API

Every error looks like `{"error": "<code>", "message": "<text>"}`. Tokens in URLs are
case-insensitive (`a-001` works). Full interactive docs: `/docs`.

| Method | Path | Purpose |
|---|---|---|
| POST | `/queues` | Create a queue: `name`, `prefix` (1-4 letters), optional `default_service_seconds` (default 300) |
| GET | `/queues` | List queues |
| DELETE | `/queues/{id}` | Delete a queue and every customer in it |
| POST | `/queues/{id}/tickets` | Join a queue: optional `customer_ref`, `priority`. Returns token, position, estimate |
| GET | `/queues/{id}/status` | Waiting list with positions and estimates, serving, counters, counts |
| POST | `/counters` | Create a counter: `name`, `queue_ids` (at least one). Starts open |
| GET | `/counters` | List counters |
| PATCH | `/counters/{id}` | `{"status": "open" or "closed"}` |
| DELETE | `/counters/{id}` | Delete a counter and the customer it is serving |
| POST | `/counters/{id}/next` | Call the next eligible customer |
| POST | `/tickets/{token}/serve` | `{"counter_id": n}`: mark served |
| POST | `/tickets/{token}/skip` | `{"counter_id": n}`: mark skipped (no-show) |
| POST | `/tickets/{token}/cancel` | Cancel a waiting or serving ticket |
| GET | `/tickets/{token}` | Status, position, estimate, counter |
| GET | `/health` | Health check |

`API_EXAMPLES.md` has a ready-to-run `curl` command for every endpoint, in demo order.
On Windows PowerShell use `curl.exe` instead of `curl`.

## How it works

**Unique tokens.** Each queue keeps a counter. Joining reads it, creates the ticket and
increments it in one database transaction, so two people can never get the same number.

**No double processing.** Every status change is one conditional update
(`UPDATE ... WHERE status = <expected>`). If another request got there first, nothing changes
and the caller gets a `409`. Two counters can never call the same customer.

**Ticket life cycle**

```
waiting --call next--> serving --serve--> served
   |                      |-----skip----> skipped
   |                      |----cancel---> cancelled
   |----cancel----------> cancelled
serving --counter closes--> waiting   (keeps its original place in line)
```

**Order** is priority first (emergency, special, normal), then arrival time. A customer sent
back by a closing counter returns to their original place.

**Wait-time estimate.** For each open counter serving the queue, the system knows when it will
be free (time left on its current customer, or 0 if idle) and its average service time (its last
10 services, or the queue's default if there is no history yet). People ahead are handed, in
order, to whichever counter frees up first; your estimate is when the next counter frees up
after that.

| Situation | Estimate |
|---|---|
| 1 idle counter, 5 min average, 2 people ahead | 10 min |
| 2 idle counters, 4 people ahead | 10 min |
| One counter idle, nobody ahead | 0 (served right away) |
| A fast and a slow counter | The fast one takes more customers |
| No open counter | no estimate (`null`, reason `no_open_counter`) |

Positions and estimates are **calculated on every read, never stored**, so they are always
consistent with the current queue without any update code.

**Limits of the estimate:** it assumes steady service times, and a counter shared by several
queues is treated as fully available to each of them.

## Tests

```powershell
.\.venv\Scripts\python -m pytest -q
```

49 tests, including:

- 30 people joining at the same moment get 30 unique, sequential tokens.
- 5 counters calling at once for 1 waiting customer: exactly one wins.
- Serving or cancelling twice returns `409`.
- Estimates update when a second counter opens, a customer cancels, or the only counter closes.
- Priority order: emergency, then special, then normal, first come first served within each.
- A counter closing mid-service returns the customer to their original place.
- Deleting queues and counters cleans up everything related.

The concurrency tests run real threads, each with its own database connection.

## Edge cases handled

| Case | Result |
|---|---|
| Counter already serving calls next | `409 counter_busy` |
| Nobody waiting in the counter's queues | `404 no_waiting_customers` |
| Closed counter calls next | `409 counter_closed` |
| Serve, skip or cancel a ticket that is already finished | `409 invalid_state` |
| Serve or skip from a counter that did not call the ticket | `409 wrong_counter` |
| Same `customer_ref` twice in one queue while active | `409 duplicate_customer` (no token number is wasted) |
| Same customer in another queue, or rejoining after being finished | allowed |
| No open counter for a queue | estimate `null`, reason `no_open_counter` |
| No service history yet | uses the queue's default service time |
| Customer takes longer than average | remaining time stops at 0, never negative |
| Unknown queue, counter or token | `404` |
| Empty name, bad prefix, invalid priority, empty `queue_ids`, bad JSON | `400 validation_error` |
| Duplicate queue name, prefix or counter name | `409` |
| Deleting a queue or counter | its customers are deleted with it |

## Project structure

```
index.py             entry point for Vercel
vercel.json          Vercel configuration
app/
  main.py            app setup, UI and static routes
  db.py              database connections, schema, transactions
  errors.py          uniform error responses
  schemas.py         request and response models
  routers/           thin HTTP layer (queues, counters, tickets)
  services/          all the logic (tokens, state changes, estimates, status views)
  static/            web UI: index.html, style.css, app.js
tests/               pytest suite
demo.py              scripted walkthrough against a running server
API_EXAMPLES.md      curl examples for every endpoint
```

## Assumptions

- Prefixes are stored in uppercase. Numbers are padded to 3 digits and keep growing past 999.
- There is no login: anyone can cancel a ticket, but serve and skip must come from the counter
  that called it.
- Skipped and cancelled customers do not count toward average service times, so no-shows do
  not distort estimates.
- Priorities are strict, so constant emergencies can starve normal customers (see "next steps").
- A counter is tied to its queues when created. Deleting a queue removes it from its counters.
- One SQLite file is enough for a single site. If the database stays busy for over 5 seconds,
  the API returns `503 database_busy` instead of failing.

## What I would add next

- Push updates to screens (Server-Sent Events or WebSockets) instead of 2-second polling.
- Recall: bring a skipped customer back to the front within a grace period.
- Priority aging, so long-waiting normal customers are eventually promoted.
- Login for staff, and Postgres for multi-site deployments. The conditional-update pattern
  carries over unchanged.
