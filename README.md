# 🏪 Supermarket Ops Agent

Run a small Indian kirana store from a Telegram chat. No admin panel, no
intent router — one PydanticAI agent, one set of tools, and the model
decides what to call and in what order.

> **TL;DR** — One agent, one toolbox, no state machine. Money lives in
> integer, stock only moves in one atomic place, and every guardrail
> (oversell, below-cost pricing, phantom khata settlement) is enforced in
> code, not prompt text.

# Contents

- [Harness: PydanticAI, and why](#harness-pydanticai-and-why)
- [Architecture at a glance](#architecture-at-a-glance)
- [Control loop](#control-loop)
- [Tool surface](#tool-surface)
- [How each hard part is solved](#how-each-hard-part-is-solved)
- [Data model](#data-model)
- [Running it](#running-it)
- [Live bot](#live-bot)

---

# Harness: PydanticAI, and why

- **Provider-agnostic by one env var.** `AGENT_MODEL=openai:gpt-4o`,
  `google:gemini-3-flash-preview`, or `groq:openai/gpt-oss-20b` — no code
  changes. `AGENT_FALLBACK_MODELS` adds a comma-separated chain (via
  pydantic-ai's `FallbackModel`) that auto-advances to the next provider on
  a rate-limit / quota / payment error, so a single provider's free-tier cap
  can't take the bot down. The chain advances on an **error, never on
  slowness** — a drained free-tier bucket often throttles rather than
  refusing, so `agent.py`'s `REQUEST_TIMEOUT_SECONDS` caps each request and
  turns a stall into the error that triggers failover.
- **Tools are plain typed Python functions**, not a DSL. Business logic
  (oversell guard, GST math, idempotent finalize) lives in `services/`;
  `tools/*.py` are thin wrappers, so there's no temptation to encode rules
  in prompt text.
- **`ModelRetry` is a first-class primitive.** A tool refusing an action (no
  stock, no khata, selling below cost) raises `ModelRetry(message)`, which
  feeds back to the model as a retry prompt instead of crashing the turn —
  "confirm or refuse," not "hope the prompt handles it."
- **No graph, no per-command nodes.** `Agent(model, tools=[...])` with a
  single control loop — the opposite of a LangGraph-style state machine.

# Architecture at a glance

```mermaid
flowchart LR
    U["Telegram\nowner"] -->|message| App["app.py"]
    App -->|text + history| Agent["store_agent\n(PydanticAI)"]
    Agent -->|tool calls| Tools["tools/*.py"]
    Tools --> Services["services/*.py\n(business rules)"]
    Services --> DB[("SQLite\nWAL mode")]
    Agent -.->|pending_files| App
    App -.->|PDF / PPTX| U
```

`agent.py` is the entire routing layer — there's no regex/keyword dispatch
anywhere in the system.

# Control loop

One `store_agent.run(text, deps=AgentDeps(session, chat_id), instructions=...,
message_history=...)` call per Telegram message. The model reads the message
and recent history, decides which tool(s) to call, the tools execute against
the DB, results feed back into context, and the model keeps calling tools
until it has a final answer:

```mermaid
sequenceDiagram
    participant U as Owner (Telegram)
    participant Ag as store_agent
    participant T as tools/
    participant S as services/
    participant DB as SQLite

    U->>Ag: "2kg sugar, 1 Maggi"
    Ag->>T: get_product("sugar")
    T->>S: resolve_product()
    S->>DB: query
    DB-->>Ag: match found
    Ag->>T: add_item(sugar, 2kg)
    T->>S: decrement_stock()
    S->>DB: UPDATE ... WHERE stock_qty >= qty
    Ag->>T: add_item(maggi, 1)
    Ag->>T: finalize_bill()
    T->>S: finalize_bill()
    S->>DB: SAVEPOINT + status flip
    DB-->>Ag: bill total + GST split
    Ag-->>U: "Total ₹142.50 (GST ₹12.50). Paid?"
```

Two things ride outside that loop:

- **`instructions`** is rebuilt from the DB on every call (not cached in
  history) so preferences survive `/new` and a restart.
- **`AgentDeps.pending_files`** lets a tool hand back a generated PDF/PPTX
  path without smuggling it through text output — `app.py` sends whatever's
  in the list as a document after the run completes.

# Tool surface

Backed by `services/`, which is where every rule actually lives:

| Module | Tools | Rule enforced in `services/` |
|---|---|---|
| 📦 `products.py` | get/create/update, `resolve_product` (shared ambiguity guard) | never sell below cost |
| 📊 `inventory.py` | receive_stock, get_stock, low_stock | stock only moves through `stock_engine` |
| 🧾 `billing.py` | quick_bill (one-shot), start/add/remove/change/finalize/cancel bill | oversell guard, GST split, idempotent finalize |
| 📒 `khata.py` | credit, payment, balance, history | refuses to settle a khata that was never opened |
| 📈 `reports.py` | daily/weekly summary, top products, GST report | reads only `status='finalized'` bills |
| 📄 `invoice.py` / `analytics.py` | invoice PDF, sales PPTX | real ReportLab / python-pptx + matplotlib output |
| ⚙️ `preferences.py` | set/get preference | writes the row every turn's system prompt reads |

# How each hard part is solved

| Challenge | How it's solved |
|---|---|
| **Grounding** | Every price/GST/stock figure comes from a fresh DB read; the system prompt forbids stating a number a tool didn't just return. |
| **Oversell guard** | `stock_engine.decrement_stock` is one atomic `UPDATE ... WHERE stock_qty >= :qty`, checked by `rowcount` — can't race. |
| **GST correctness** | `services/gst.py` works in integer paise and splits CGST/SGST with odd paise routed to SGST, so a bill's breakup always foots exactly. |
| **Multi-turn bills** | `Bill.status` moves `draft → finalized/cancelled`; stock moves in exactly one place (`finalize_bill`), so an abandoned draft never needs "un-decrementing." |
| **Idempotency (2 layers)** | Transport: `idempotency.claim_update` records each Telegram `update_id` before any real work starts. Business: `finalize_bill`'s status flip (`WHERE status='draft'`) means calling it twice just returns the already-finalized bill, never double-decrements. |
| **Concurrency** | SQLite in WAL mode with a `busy_timeout`; inside `finalize_bill`, the status flip + all stock decrements run in one `SAVEPOINT`, so a mid-bill oversell unwinds everything cleanly. Every tool is `sequential=True` since several tool calls in one turn share a single non-thread-safe sqlite3 connection. |
| **Guardrails** | Below-cost pricing, oversell, and settling a nonexistent khata all raise `ModelRetry` from `services/`, not a prompt instruction — the model can explain the refusal but can't talk past it. |
| **Access control** | `OWNER_USER_IDS` is an allowlist of Telegram **user** IDs (stable, unlike usernames; not chat IDs, which can be a group). It's a `filters.User(...) & filters.ChatType.PRIVATE` filter on every handler, so an unguarded handler added later can't become a way in, and the bot refuses to start if the variable is unset — a config slip is never the permissive case. Strangers get no reply (that would confirm the bot is live); the attempt is logged with its user ID. |
| **Real artifacts** | `tools/invoice.py` builds a genuine tax invoice (ReportLab, per-item HSN/CGST/SGST). `tools/analytics.py` builds a PPTX (python-pptx + matplotlib) with real charts — top products, payment split, GST by slab, stock health. |
| **Memory across sessions** | `Preference` is a singleton row; `instructions` is rebuilt from it every turn, so `/new` clears conversation history in `app.py` but never touches the DB — preferences survive it and a restart. |

# Data model

`db/models.py`:

- `Product`
- `Bill` / `BillItem` — snapshots name/HSN/price/GST at sale time
- `Khata` / `KhataTransaction`
- `Preference` (singleton)
- `ProcessedUpdate` (Telegram dedup)

Money is integer paise everywhere, never float; quantities use `Numeric` so
loose kg/g sales are exact.

# Running it

```bash
python -m venv .venv && source .venv/bin/activate   # or .venv\Scripts\activate on Windows
pip install -r requirements.txt
cp .env.example .env    # fill in TELEGRAM_BOT_TOKEN, OWNER_USER_IDS, one model API key
python seed.py           # creates tables + a starter catalogue of real SKUs
python app.py            # also creates any missing tables on startup
```

`/new` in the chat starts a fresh conversation (clears history only);
standing preferences and all store data persist regardless.

# Live bot

Telegram: **@personal_tweet_bot**