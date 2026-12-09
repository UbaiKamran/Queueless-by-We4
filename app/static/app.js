"use strict";

const $ = (id) => document.getElementById(id);
let trackedToken = null;
let activeTab = "customer";
let toastTimer = null;
let inflight = 0;

/* ---------- helpers ---------- */

// Calls the backend and returns the parsed JSON; throws Error(server message) on any failure.
async function api(method, path, body) {
  const opts = { method, headers: {} };
  if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  let res;
  try {
    res = await fetch(path, opts);
  } catch (e) {
    throw new Error("Cannot reach the server");
  }
  let data = null;
  try { data = await res.json(); } catch (e) { /* empty body */ }
  if (!res.ok) throw new Error((data && data.message) || `Request failed (${res.status})`);
  return data;
}

// Shows a green (success) or red (error) message at the top right for 3 seconds.
function toast(message, isError = false) {
  const t = $("toast");
  t.textContent = message;
  t.className = "show" + (isError ? " error" : "");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.className = ""; }, 3000);
}

// Runs an async action and turns any thrown error into an error toast.
async function guard(fn) {
  try { return await fn(); } catch (e) { toast(e.message, true); }
}

// Disables a button while its request runs. restore=false leaves the final enabled state to the caller (staff buttons).
async function busy(btn, fn, restore = true) {
  if (btn.disabled) return;
  btn.disabled = true;
  inflight++;
  try { return await fn(); } finally {
    inflight--;
    if (restore) btn.disabled = false;
  }
}

// Builds a DOM element; text goes in through textContent so user input is never parsed as HTML.
function el(tag, className, text) {
  const n = document.createElement(tag);
  if (className) n.className = className;
  if (text !== undefined) n.textContent = text;
  return n;
}

// Builds a colored badge (status or priority: waiting, serving, served, skipped, cancelled, open, closed, normal, special, emergency).
function badge(status) { return el("span", "badge " + status, status); }

// Builds a "label / big value / small note" box used on the ticket card.
function statBox(label, value, note) {
  const b = el("div", "stat");
  b.append(el("span", "", label), el("b", "", value));
  if (note) b.appendChild(el("small", "", note));
  return b;
}

// Turns eta_seconds into "about N min", "less than 1 min", or "No counter open" when the ETA is null.
function formatEta(seconds) {
  if (seconds === null || seconds === undefined) return "No counter open";
  if (seconds < 60) return "less than 1 min";
  return `about ${Math.ceil(seconds / 60)} min`;
}

// Fills a <select> with options and keeps the previous selection if it still exists.
function fillSelect(select, items, labelOf) {
  const prev = select.value;
  select.replaceChildren(...items.map((i) => {
    const o = el("option", "", labelOf(i));
    o.value = i.id;
    return o;
  }));
  if (items.some((i) => String(i.id) === prev)) select.value = prev;
}

/* ---------- tabs ---------- */

// Switches the visible tab and refreshes its data. Calls nothing itself.
function showTab(name) {
  activeTab = name;
  document.querySelectorAll("#tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  document.querySelectorAll(".tab").forEach((s) => s.classList.toggle("active", s.id === name));
  document.body.classList.toggle("board-mode", name === "board");
  refreshActive();
}

// Refreshes whichever tab is showing. Used on tab switch and by the 2-second poll.
function refreshActive() {
  if (activeTab === "customer") { loadQueueOptions(); refreshTracked(); }
  else if (activeTab === "staff") refreshStaff();
  else if (activeTab === "board") refreshBoard();
  else if (activeTab === "setup") loadSetupQueues();
}

/* ---------- customer tab ---------- */

// Loads the queue dropdown. GET /queues
async function loadQueueOptions() {
  const queues = await guard(() => api("GET", "/queues"));
  if (!queues) return;
  fillSelect($("join-queue"), queues, (q) => `${q.name} (${q.prefix})`);
  if (!queues.length) $("join-queue").replaceChildren(el("option", "", "No queues yet (see Setup tab)"));
}

// Issues a token for the chosen queue and starts tracking it. POST /queues/{id}/tickets
function getToken() {
  return busy($("join-btn"), async () => {
    const queueId = $("join-queue").value;
    if (!queueId) return toast("Create a queue first (Setup tab)", true);
    const body = { priority: $("join-priority").value };
    const ref = $("join-ref").value.trim();
    if (ref) body.customer_ref = ref;
    const t = await guard(() => api("POST", `/queues/${queueId}/tickets`, body));
    if (t) {
      trackedToken = t.token;
      $("track-input").value = t.token;
      renderTicket(t);
      toast(`Your token is ${t.token}`);
    }
  });
}

// Starts tracking whatever token is typed in the box. GET /tickets/{token}
function startTracking() {
  return busy($("track-btn"), async () => {
    const v = $("track-input").value.trim();
    if (!v) return toast("Enter a token", true);
    trackedToken = v.toUpperCase();
    await refreshTracked();
  });
}

// Re-fetches the tracked token and redraws it. GET /tickets/{token}
async function refreshTracked() {
  if (!trackedToken) return;
  try {
    renderTicket(await api("GET", `/tickets/${encodeURIComponent(trackedToken)}`));
  } catch (e) {
    $("ticket-view").hidden = false;
    $("ticket-view").replaceChildren(el("p", "empty", e.message));
    trackedToken = null;
  }
}

// Draws the big result card: token, then Position and Estimated wait boxes. No API call.
function renderTicket(t) {
  const box = $("ticket-view");
  box.hidden = false;
  const kids = [el("div", "muted small", "Your token"), el("div", "token", t.token), el("div", "center")];
  kids[2].appendChild(badge(t.status));
  if (t.status === "waiting") {
    kids.push(el("div", "stats"));
    kids[3].append(statBox("Position", `#${t.position}`, t.ahead === 0 ? "You are next" : `${t.ahead} ahead of you`),
      statBox("Estimated wait", formatEta(t.eta_seconds)));
  } else if (t.status === "serving") {
    kids.push(el("div", "stats"));
    kids[3].append(statBox("Status", "Your turn"), statBox("Go to", `Counter ${t.counter_id}`));
  } else {
    kids.push(el("p", "empty", `This ticket is ${t.status}.`));
  }
  box.replaceChildren(...kids);
}

/* ---------- staff tab ---------- */

// Loads counters into the dropdown, then redraws the selected counter. GET /counters
async function refreshStaff() {
  const counters = await guard(() => api("GET", "/counters"));
  if (!counters) return;
  fillSelect($("staff-counter"), counters, (c) => `${c.name} (${c.status})`);
  await renderStaff(counters.find((c) => String(c.id) === $("staff-counter").value));
}

// Shows the Now Serving card with its buttons, and the next waiting tickets. GET /tickets/{token}, GET /queues/{id}/status
async function renderStaff(counter) {
  const has = !!counter;
  const open = has && counter.status === "open";
  const serving = has && !!counter.serving_token;
  $("staff-toggle").textContent = !has ? "-" : open ? "Close counter" : "Open counter";
  $("staff-toggle").disabled = !has;
  $("staff-actions").hidden = !serving;
  $("staff-next").hidden = serving;
  $("staff-next").disabled = !open;
  ["staff-serve", "staff-skip", "staff-cancel"].forEach((id) => { $(id).disabled = false; });
  $("staff-info").textContent = has ? `Serves queue ids: ${counter.queue_ids.join(", ")}` : "No counters yet. Use the Setup tab.";

  const current = $("staff-current");
  const label = el("div", "label", "Now serving");
  if (serving) {
    const t = await guard(() => api("GET", `/tickets/${counter.serving_token}`));
    if (t) current.replaceChildren(label, el("div", "token", t.token), badge(t.status),
      el("div", "muted", t.customer_ref ? `Customer: ${t.customer_ref}` : "No customer name"));
  } else {
    const msg = open ? "Ready for the next customer" : has ? "This counter is closed" : "No counter selected";
    current.replaceChildren(label, el("div", "token empty", "-"), el("div", "muted", msg));
  }

  const list = $("staff-waiting");
  const rows = [];
  if (has) {
    for (const qid of counter.queue_ids) {
      const s = await guard(() => api("GET", `/queues/${qid}/status`));
      if (!s) continue;
      rows.push(el("div", "muted small", `${s.queue.name}: ${s.counts.waiting} waiting`));
      s.waiting.slice(0, 5).forEach((w) => {
        const row = el("div", "item");
        row.append(el("span", "pos", `#${w.position}`), el("b", "", w.token), badge(w.priority), el("span", "eta", formatEta(w.eta_seconds)));
        rows.push(row);
      });
      if (!s.waiting.length) rows.push(el("div", "empty", "No customers waiting"));
    }
  }
  if (!rows.length) rows.push(el("div", "empty", "No customers waiting"));
  list.replaceChildren(...rows);
}

// Runs a staff action on the selected counter, then always refreshes the card. Path is built by the caller.
async function staffAction(method, pathFor, bodyFor) {
  const counters = await guard(() => api("GET", "/counters"));
  const c = counters && counters.find((x) => String(x.id) === $("staff-counter").value);
  if (!c) return toast("Select a counter", true);
  const r = await guard(() => api(method, pathFor(c), bodyFor ? bodyFor(c) : undefined));
  await refreshStaff();
  return r;
}

// Calls the next customer. POST /counters/{id}/next
function callNext() {
  return busy($("staff-next"), async () => {
    const t = await staffAction("POST", (c) => `/counters/${c.id}/next`);
    if (t) toast(`Calling ${t.token}`);
  }, false);
}

// Marks the current ticket served. POST /tickets/{token}/serve (sends counter_id)
function markServed() {
  return busy($("staff-serve"), () =>
    staffAction("POST", (c) => `/tickets/${c.serving_token}/serve`, (c) => ({ counter_id: c.id })), false);
}

// Marks the current ticket skipped (no-show). POST /tickets/{token}/skip (sends counter_id)
function markSkipped() {
  return busy($("staff-skip"), () =>
    staffAction("POST", (c) => `/tickets/${c.serving_token}/skip`, (c) => ({ counter_id: c.id })), false);
}

// Cancels the current ticket. POST /tickets/{token}/cancel
function markCancelled() {
  return busy($("staff-cancel"), () =>
    staffAction("POST", (c) => `/tickets/${c.serving_token}/cancel`), false);
}

// Opens or closes the selected counter. PATCH /counters/{id}
function toggleCounter() {
  return busy($("staff-toggle"), () =>
    staffAction("PATCH", (c) => `/counters/${c.id}`, (c) => ({ status: c.status === "open" ? "closed" : "open" })), false);
}

/* ---------- display board ---------- */

// Redraws the board in two columns: Now Serving (token and counter) and Next (5 tokens). GET /queues, GET /queues/{id}/status
async function refreshBoard() {
  let queues;
  try { queues = await api("GET", "/queues"); } catch (e) { return; }
  const left = el("div", "board-col");
  const right = el("div", "board-col");
  left.appendChild(el("h2", "", "Now Serving"));
  right.appendChild(el("h2", "", "Next"));
  if (!queues.length) left.appendChild(el("div", "board-empty", "No queues yet"));
  for (const q of queues) {
    let s;
    try { s = await api("GET", `/queues/${q.id}/status`); } catch (e) { continue; }
    const now = el("div", "board-block");
    now.appendChild(el("h3", "", q.name));
    if (!s.serving.length) now.appendChild(el("div", "board-empty", "No one being served"));
    s.serving.forEach((x) => {
      const row = el("div", "serving-row", x.token + " ");
      row.appendChild(el("small", "", `Counter ${x.counter_id}`));
      now.appendChild(row);
    });
    const next = el("div", "board-block");
    next.appendChild(el("h3", "", q.name));
    const chips = el("div", "chips");
    s.waiting.slice(0, 5).forEach((w) => chips.appendChild(el("span", "chip", w.token)));
    next.appendChild(s.waiting.length ? chips : el("div", "board-empty", "No one waiting"));
    left.appendChild(now);
    right.appendChild(next);
  }
  $("board-grid").replaceChildren(left, right);
}

/* ---------- setup tab ---------- */

// Draws a checkbox per queue for the new-counter form. GET /queues
async function loadSetupQueues() {
  const queues = await guard(() => api("GET", "/queues"));
  if (!queues) return;
  const box = $("c-queues");
  const checked = new Set([...box.querySelectorAll("input:checked")].map((c) => c.value));
  box.replaceChildren();
  if (!queues.length) box.textContent = "Create a queue first.";
  queues.forEach((q) => {
    const lab = el("label");
    const cb = el("input");
    cb.type = "checkbox";
    cb.value = q.id;
    cb.checked = checked.has(String(q.id));
    lab.append(cb, `${q.name} (${q.prefix})`);
    box.appendChild(lab);
  });
  renderQueueList(queues);
  const counters = await guard(() => api("GET", "/counters"));
  if (counters) renderCounterList(counters, queues);
}

// Lists every queue with a Delete button. No API call.
function renderQueueList(queues) {
  const list = $("queue-list");
  if (!queues.length) return list.replaceChildren(el("div", "empty", "No queues yet"));
  list.replaceChildren(...queues.map((q) => {
    const row = el("div", "item");
    const del = el("button", "", "Delete");
    del.addEventListener("click", () => deleteQueue(del, q));
    row.append(el("b", "", q.name), el("span", "muted", `prefix ${q.prefix}`), del);
    return row;
  }));
}

// Two-step delete: first click arms the button, second click (within 4 s) deletes, along with its customers. DELETE path, then reloads the lists.
function deleteItem(btn, path, label) {
  if (!btn.classList.contains("danger")) {
    btn.classList.add("danger");
    btn.textContent = "Confirm delete?";
    setTimeout(() => { btn.classList.remove("danger"); btn.textContent = "Delete"; }, 4000);
    return;
  }
  return busy(btn, async () => {
    const done = await guard(() => api("DELETE", path));
    if (done) {
      const n = done.removed_customers;
      toast(n ? `${label} deleted, ${n} customer${n === 1 ? "" : "s"} removed` : `${label} deleted`);
    }
    loadSetupQueues();
  });
}

// Deletes a queue and every customer in it. DELETE /queues/{id}
function deleteQueue(btn, q) { return deleteItem(btn, `/queues/${q.id}`, `Queue ${q.name}`); }

// Lists every counter with its status, queues and a Delete button. No API call.
function renderCounterList(counters, queues) {
  const list = $("counter-list");
  if (!counters.length) return list.replaceChildren(el("div", "empty", "No counters yet"));
  const prefix = Object.fromEntries(queues.map((q) => [q.id, q.prefix]));
  list.replaceChildren(...counters.map((c) => {
    const row = el("div", "item");
    const del = el("button", "", "Delete");
    del.addEventListener("click", () => deleteCounter(del, c));
    const serves = c.queue_ids.map((id) => prefix[id] || id).join(", ") || "no queues";
    row.append(el("b", "", c.name), badge(c.status), el("span", "muted", serves), del);
    return row;
  }));
}

// Deletes a counter and the customer it is serving. DELETE /counters/{id}
function deleteCounter(btn, c) { return deleteItem(btn, `/counters/${c.id}`, `Counter ${c.name}`); }

// Creates a queue from the form. POST /queues
function createQueue() {
  return busy($("q-btn"), async () => {
    const body = { name: $("q-name").value.trim(), prefix: $("q-prefix").value.trim(), default_service_seconds: Number($("q-secs").value) || 300 };
    const q = await guard(() => api("POST", "/queues", body));
    if (q) { toast(`Queue ${q.name} created`); $("q-name").value = ""; $("q-prefix").value = ""; loadSetupQueues(); }
  });
}

// Creates a counter serving the ticked queues. POST /counters
function createCounter() {
  return busy($("c-btn"), async () => {
    const ids = [...document.querySelectorAll("#c-queues input:checked")].map((c) => Number(c.value));
    const c = await guard(() => api("POST", "/counters", { name: $("c-name").value.trim(), queue_ids: ids }));
    if (c) { toast(`Counter ${c.name} created`); $("c-name").value = ""; loadSetupQueues(); }
  });
}

// Creates 2 queues, 3 counters and a few tickets, skipping any that already exist. GET/POST /queues, GET/POST /counters, POST /queues/{id}/tickets
function loadDemoData() {
  return busy($("demo-btn"), () => guard(async () => {
    const queues = await api("GET", "/queues");
    const counters = await api("GET", "/counters");
    const ensureQueue = async (name, prefix, secs) =>
      queues.find((q) => q.name === name || q.prefix === prefix) || api("POST", "/queues", { name, prefix, default_service_seconds: secs });
    const accounts = await ensureQueue("Accounts", "A", 240);
    const loans = await ensureQueue("Loans", "L", 600);
    const ensureCounter = async (name, queue_ids) =>
      counters.find((c) => c.name === name) || api("POST", "/counters", { name, queue_ids });
    await ensureCounter("Desk 1", [accounts.id]);
    await ensureCounter("Desk 2", [accounts.id, loans.id]);
    await ensureCounter("Desk 3", [loans.id]);
    let added = 0;
    const tickets = [[accounts, "demo-a1", "normal"], [accounts, "demo-a2", "normal"], [accounts, "demo-a3", "emergency"], [loans, "demo-l1", "normal"], [loans, "demo-l2", "special"]];
    for (const [q, ref, priority] of tickets) {
      try { await api("POST", `/queues/${q.id}/tickets`, { customer_ref: ref, priority }); added++; } catch (e) { /* already queued */ }
    }
    toast(`Demo data ready (${added} new tickets)`);
    loadSetupQueues();
  }));
}

/* ---------- wiring ---------- */

document.querySelectorAll("#tabs button").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));
$("join-btn").addEventListener("click", getToken);
$("track-btn").addEventListener("click", startTracking);
$("track-input").addEventListener("keydown", (e) => { if (e.key === "Enter") startTracking(); });
$("staff-counter").addEventListener("change", refreshStaff);
$("staff-next").addEventListener("click", callNext);
$("staff-serve").addEventListener("click", markServed);
$("staff-skip").addEventListener("click", markSkipped);
$("staff-cancel").addEventListener("click", markCancelled);
$("staff-toggle").addEventListener("click", toggleCounter);
$("q-btn").addEventListener("click", createQueue);
$("c-btn").addEventListener("click", createCounter);
$("demo-btn").addEventListener("click", loadDemoData);

// Polls every 2 seconds for tabs with live data (not Setup), and pauses while a button request is running.
setInterval(() => { if (activeTab !== "setup" && inflight === 0) refreshActive(); }, 2000);
showTab("customer");
