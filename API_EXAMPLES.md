# QueueLess API examples

All commands use bash syntax against a fresh database (`python -m uvicorn app.main:app`).
**PowerShell users:** call `curl.exe` instead of `curl` (in PowerShell `curl` is an alias for
`Invoke-WebRequest`), and wrap JSON bodies in single quotes with the inner double quotes escaped,
e.g. `curl.exe -X POST ... -d '{\"name\":\"Accounts\",\"prefix\":\"A\"}'`.
Swagger UI with a "Try it out" button for every endpoint is at http://127.0.0.1:8000/docs.

```bash
BASE=http://127.0.0.1:8000
```

## 1. Create queues

```bash
curl -s -X POST $BASE/queues -H "Content-Type: application/json" \
  -d '{"name": "Accounts", "prefix": "A", "default_service_seconds": 240}'
# {"id":1,"name":"Accounts","prefix":"A","default_service_seconds":240}

curl -s -X POST $BASE/queues -H "Content-Type: application/json" \
  -d '{"name": "Loans", "prefix": "L", "default_service_seconds": 600}'
```

## 2. List queues

```bash
curl -s $BASE/queues
```

## 3. Create counters

```bash
curl -s -X POST $BASE/counters -H "Content-Type: application/json" \
  -d '{"name": "Desk 1", "queue_ids": [1]}'
# {"id":1,"name":"Desk 1","status":"open","queue_ids":[1],"serving_token":null}

curl -s -X POST $BASE/counters -H "Content-Type: application/json" \
  -d '{"name": "Desk 2", "queue_ids": [1, 2]}'
```

## 4. Join a queue

```bash
curl -s -X POST $BASE/queues/1/tickets -H "Content-Type: application/json" \
  -d '{"customer_ref": "alice"}'
# {"token":"A-001","status":"waiting","position":1,"ahead":0,"eta_seconds":0, ...}

curl -s -X POST $BASE/queues/1/tickets -H "Content-Type: application/json" \
  -d '{"customer_ref": "bob"}'

curl -s -X POST $BASE/queues/1/tickets -H "Content-Type: application/json" \
  -d '{"customer_ref": "carol", "priority": "emergency"}'
# {"token":"A-003","priority":"emergency","position":1, ...}

# Same customer again while still active -> 409
curl -s -X POST $BASE/queues/1/tickets -H "Content-Type: application/json" \
  -d '{"customer_ref": "alice"}'
# {"error":"duplicate_customer","message":"this customer already has an active ticket in this queue"}
```

## 5. Queue status

```bash
curl -s $BASE/queues/1/status
# {"queue":{"id":1,"name":"Accounts","prefix":"A"},"open_counters":2,"eta_reason":null,
#  "serving":[],
#  "waiting":[{"token":"A-003","position":1,"priority":"emergency","eta_seconds":0},
#             {"token":"A-001","position":2,"priority":"normal","eta_seconds":0},
#             {"token":"A-002","position":3,"priority":"normal","eta_seconds":240}],
#  "counters":[...],"counts":{"waiting":3,"serving":0,"served":0,"skipped":0,"cancelled":0}}
```

## 6. Call the next customer

```bash
curl -s -X POST $BASE/counters/1/next
# {"token":"A-003","status":"serving","counter_id":1,"eta_seconds":0, ...}

curl -s -X POST $BASE/counters/2/next
# {"token":"A-001","status":"serving","counter_id":2, ...}

# Calling again while still serving -> 409 counter_busy
curl -s -X POST $BASE/counters/1/next
```

## 7. Token details (case-insensitive)

```bash
curl -s $BASE/tickets/a-002
# {"token":"A-002","status":"waiting","position":1,"ahead":0,"eta_seconds":240, ...}  (a little less as A-003's service time elapses)
```

## 8. Close a counter mid-service

```bash
curl -s -X PATCH $BASE/counters/2 -H "Content-Type: application/json" -d '{"status": "closed"}'
# A-001 goes back to waiting, in its original place (ahead of A-002)
curl -s $BASE/tickets/A-001

curl -s -X PATCH $BASE/counters/2 -H "Content-Type: application/json" -d '{"status": "open"}'
```

## 9. Serve

```bash
curl -s -X POST $BASE/tickets/A-003/serve -H "Content-Type: application/json" -d '{"counter_id": 1}'
# {"token":"A-003","status":"served", ...}

# Serving it again -> 409 invalid_state
curl -s -X POST $BASE/tickets/A-003/serve -H "Content-Type: application/json" -d '{"counter_id": 1}'
```

## 10. Skip (no-show)

```bash
curl -s -X POST $BASE/counters/1/next
# {"token":"A-001","status":"serving","counter_id":1, ...}

# Wrong counter -> 409 wrong_counter
curl -s -X POST $BASE/tickets/A-001/skip -H "Content-Type: application/json" -d '{"counter_id": 2}'

curl -s -X POST $BASE/tickets/A-001/skip -H "Content-Type: application/json" -d '{"counter_id": 1}'
# {"token":"A-001","status":"skipped", ...}
```

## 11. Cancel

```bash
curl -s -X POST $BASE/tickets/A-002/cancel
# {"token":"A-002","status":"cancelled", ...}

# Cancelling again -> 409 invalid_state
curl -s -X POST $BASE/tickets/A-002/cancel
```

## 12. No customers / no open counter

```bash
curl -s -X POST $BASE/counters/1/next
# {"error":"no_waiting_customers","message":"no customer is waiting in this counter's queues"}

curl -s -X PATCH $BASE/counters/1 -H "Content-Type: application/json" -d '{"status": "closed"}'
curl -s -X PATCH $BASE/counters/2 -H "Content-Type: application/json" -d '{"status": "closed"}'
curl -s -X POST $BASE/queues/1/tickets -H "Content-Type: application/json" -d '{}'
# {"token":"A-004","status":"waiting","position":1,"eta_seconds":null,"eta_reason":"no_open_counter", ...}
```

## 13. Delete a queue

Deletes the queue and every customer in it (waiting, being served, finished).

```bash
curl -s -X DELETE $BASE/queues/2
# {"deleted":true,"removed_customers":2}   <- waiting/serving customers that were removed
```

## 14. Delete a counter

Deletes the counter and the customer it is currently serving. Close the counter first
(`PATCH` with `"closed"`) if you would rather return that customer to the queue.

```bash
curl -s -X DELETE $BASE/counters/2
# {"deleted":true,"removed_customers":1}
```
