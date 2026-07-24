# 🎯 Supermarket Ops Agent — Candidate Interview Preparation Guide

Got it! You built (or are submitting) this project for the **BigMantra Take-Home Assignment**. If the reviewer is doing a **15–20 minute high-level interview**, they won't dig into line-by-line code. They will ask **surface-level questions**: *"Why did you pick this library over that one?"*, *"How does your agent loop work conceptually?"*, and *"What were the key trade-offs?"*

---

## ⚡ 10-Minute Rapid Fire: Surface-Level & Library Choice Questions
*(Read this first! These are the 8 most likely questions in a short screening call.)*

### 1. "Why PydanticAI over LangChain, LangGraph, or CrewAI?"
* **Your Answer:**  
  "LangGraph forces you into rigid node-per-command state machines, while LangChain carries heavy abstractions. PydanticAI is lightweight, type-safe, and lets tools be plain Python functions. It gives us two killer primitives out of the box: **`ModelRetry`** (so a tool refusal like oversell naturally forces the LLM to self-correct and explain to the user) and **`FallbackModel`** (so we can failover between Groq, Gemini, and OpenAI if a provider rate-limits)."

---

### 2. "Why SQLite over PostgreSQL or MongoDB?"
* **Your Answer:**  
  "For a single Indian Kirana store, SQLite in **Write-Ahead Logging (WAL) mode** gives zero-config, embedded, ACID-compliant durability in a single file with zero infrastructure overhead. Money is stored in integer paise so we get exact financial safety without needing a hosted database."

---

### 3. "Why ReportLab for PDFs over HTML-to-PDF tools like WeasyPrint or Puppeteer?"
* **Your Answer:**  
  "ReportLab is a pure Python package with zero external system dependencies (unlike Puppeteer which needs Headless Chrome, or WeasyPrint which needs GTK/Pango C-libraries). It compiles GST-compliant PDF tax invoices programmatically in under 100 milliseconds."

---

### 4. "Why python-pptx + Matplotlib for the sales deck over Google Slides API?"
* **Your Answer:**  
  "It runs 100% locally and offline without requiring Google OAuth, API key setup, or external network requests. It dynamically generates chart images with Matplotlib and embeds them into a native `.pptx` presentation that the shopkeeper can download directly in Telegram."

---

### 5. "Why python-telegram-bot over a custom Web App or WhatsApp?"
* **Your Answer:**  
  "The brief specified a Telegram chat interface. `python-telegram-bot` provides clean async polling/webhooks and native support for sending generated PDF and PPTX documents (`reply_document`) back to the user without needing expensive WhatsApp Business API approvals."

---

### 6. "How do you stop the AI from making up product prices or tax rates?"
* **Your Answer:**  
  "Strict grounding! The system prompt forbids the LLM from stating any price, stock quantity, or GST percentage unless it just received it from a database tool call. The SQLite database is the only source of truth."

---

### 7. "How do you handle edge cases like overselling stock or selling below cost?"
* **Your Answer:**  
  "We don't trust prompt instructions alone because LLMs can hallucinate. Hard business rules live in Python code in `services/`. If stock is insufficient or price is below cost, the Python service raises `ModelRetry(reason)`, forcing the LLM to catch the refusal and explain it politely to the shopkeeper."

---

### 8. "If you had 2 more days to work on this, what would you add?"
* **Your Answer:**  
  "I'd add **Voice-Note Ordering** (transcribing Hindi/English voice notes via OpenAI Whisper into bills), **WhatsApp Business API integration**, and **Automated Weekly Deck Scheduling** (sending a sales summary PPTX automatically every Sunday evening)."

---

## 📑 Detailed Table of Contents
1. [⚡ 10-Minute Rapid Fire: Surface-Level & Library Choice Questions](#-10-minute-rapid-fire-surface-level--library-choice-questions)
2. [Core Architecture & Agent Design](#1-core-architecture--agent-design)
3. [Concurrency, Idempotency & Database Safety](#2-concurrency-idempotency--database-safety)
4. [Financial Precision & GST Domain Rules](#3-financial-precision--gst-domain-rules)
5. [LLM Reliability, Guardrails & Error Handling](#4-llm-reliability-guardrails--error-handling)
6. [Memory, State & Production Scalability](#5-memory-state--production-scalability)
7. [Hardcore Technical & Low-Level Python/SQL Questions](#6-hardcore-technical--low-level-pythonsql-questions)
8. [Quick Cheat Sheet of Your Codebase](#7-quick-cheat-sheet-of-your-codebase)

---

## 1. Core Architecture & Agent Design

### Q1: "Why did you pick PydanticAI as your framework instead of LangGraph, LlamaIndex, or building a custom state machine?"

> **What the interviewer is probing for:**  
> Did you understand the brief? The assignment explicitly says: *"We are explicitly not asking for a LangGraph-style, node-per-command state machine — that misreads the task."* They want to hear that you understand **pure model-orchestrated agent loops** vs rigid DAG graphs.

#### 💬 Your Answer (Talking Points):
- **Model as Orchestrator, not a DAG:** "A Kirana store owner types in messy, natural human language like *'make a bill: 2kg sugar, 4 maggi, put on Ramesh credit'*. A graph-based DAG or state machine forces you to write hardcoded nodes for every command edge case. With PydanticAI, I provide typed Python tool definitions (`ALL_TOOLS`), and the LLM acts as the central reasoner—deciding which tools to call, in what sequence, chaining multiple calls in a single turn."
- **Clean Business Logic Separation:** "Tools in PydanticAI are plain typed Python functions. My business rules (oversell guards, GST math, Khata rules) live in `services/`, while `tools/*.py` are thin wrappers. There's zero business logic in prompt text."
- **First-Class Refusal Primitive (`ModelRetry`):** "PydanticAI natively supports `ModelRetry`. When a business rule fails (e.g., oversell or selling below cost), the tool raises `ModelRetry(message)`. The framework feeds this back to the model as context in the same turn so it can politely refuse or ask clarifying questions."
- **Multi-Provider Failover:** "I used `FallbackModel` in PydanticAI. If one provider (e.g., Groq or Gemini) hits a 429 rate limit or 5xx outage, it seamlessly failovers to a fallback model chain defined in `.env` without dropping the Telegram update."

---

### Q2: "Show me where your intent routing logic lives. How do you decide whether the user wants to restock, bill, or check Khata?"

> **What the interviewer is probing for:**  
> They are checking if you secretly built a regex or keyword classifier! In the assignment spec, Section 1 states: *"If you find yourself writing a large if/elif intent router full of regexes, you’ve taken the wrong turn."*

#### 💬 Your Answer (Talking Points):
- **There is NO intent router:** Point directly to `agent.py`.
- "There is literally **zero regex or keyword routing** in the entire project. `agent.py` is the single entry point. I register 27 tools in `ALL_TOOLS`. When a message comes from Telegram in `app.py`, it calls `store_agent.run(text)`. The LLM inspects the tool schemas, reads the prompt, and decides which tool to invoke."
- **Multi-tool execution:** "If the user says *'2kg sugar and check Ramesh balance'*, the LLM calls `get_product` / `add_item` AND `customer_balance` in a single control loop turn."

---

## 2. Concurrency, Idempotency & Database Safety

### Q3: "What happens if two customer bills are finalized at the exact same millisecond and both order the last remaining packet of Maggi? How do you prevent negative stock?"

> **What the interviewer is probing for:**  
> This is a classic concurrency trap. They want to see if you did a naive **Read-Check-Write in Python** (which suffers from Time-of-Check to Time-of-Use / TOCTOU race conditions) or if you pushed atomic enforcement to the database layer.

#### 💬 Your Answer (Talking Points):
- **Python-level checks fail under concurrency:** "If you do `if product.stock >= qty:` in Python, two racing threads will both read `stock = 1`, both evaluate `True`, and both subtract `1`, leaving stock at `-1`."
- **Atomic Database Update:** Point to `services/stock_engine.py`:
  ```python
  result = session.execute(
      update(Product)
      .where(Product.id == product_id, Product.stock_qty >= qty)
      .values(stock_qty=Product.stock_qty - qty)
  )
  if result.rowcount != 1:
      raise InsufficientStockError(...)
  ```
- **SQLite Serialization:** "SQLite's write lock serializes the updates. The first query executes, decrements stock to 0, and returns `rowcount = 1`. The second query's `WHERE stock_qty >= qty` clause fails because `stock_qty` is now 0. It returns `rowcount = 0`, which triggers `InsufficientStockError` (a `ModelRetry`), rolling back that bill cleanly!"

---

### Q4: "Telegram frequently redelivers updates if a server response is slightly delayed. How do you prevent double-billing or double-decrementing stock when Telegram sends a duplicate message?"

> **What the interviewer is probing for:**  
> Idempotency! They want to hear about **2-layer defence**: Transport-level de-duplication and Business-level state machine guards.

#### 💬 Your Answer (Talking Points):
- **Layer 1: Transport-Level Dedup:** Point to `services/idempotency.py` and `app.py`.
  - "Before processing any message, I call `claim_update(session, update_id)`. We attempt to insert Telegram's `update_id` into a `processed_updates` table. If Telegram redelivers the same update, the insert hits a unique primary key constraint, rolls back, and returns `False`. The duplicate is silently dropped before the LLM or tools are even invoked."
- **Layer 2: Business-Level Status Guard:** Point to `services/billing_engine.py`.
  - "Even if someone calls `finalize_bill` twice manually, the status transition is atomic:
    ```sql
    UPDATE bills SET status = 'finalized' WHERE id = :bill_id AND status = 'draft';
    ```
  - If the bill is already `finalized`, the status flip matches `0` rows. The engine detects this and returns the existing finalized bill without decrementing stock a second time."

---

### Q5: "What if a bill has 5 items, and item 4 fails stock validation during `finalize_bill`? Are items 1, 2, and 3 already decremented in the DB?"

> **What the interviewer is probing for:**  
> Transactional atomicity and Savepoints!

#### 💬 Your Answer (Talking Points):
- Point to `services/billing_engine.py`.
- "I use explicit **SQLite Savepoints** via `with session.begin_nested():`. Inside `finalize_bill`, the status flip and all stock decrements run inside this savepoint context."
- "If item 4 raises `InsufficientStockError` (which subclasses `ModelRetry`), Python exits the `with session.begin_nested()` block with an exception. The savepoint immediately rolls back all changes to items 1, 2, and 3 and restores the bill status to `draft` before `ModelRetry` is handed back to PydanticAI."

---

## 3. Financial Precision & GST Domain Rules

### Q6: "Why did you store money as integer paise instead of standard Python `float` or Decimal in the database?"

> **What the interviewer is probing for:**  
> Financial computing fundamentals. Floats have binary representation errors (`0.1 + 0.2 = 0.30000000000000004`).

#### 💬 Your Answer (Talking Points):
- **IEEE 754 Floating-Point Noise:** "Floating-point numbers cannot accurately represent base-10 fractions in binary. Over hundreds of bills, 1-paise drifts accumulate, causing accounting discrepancies."
- **Integer Paise Architecture:** Point to `db/models.py` and `services/gst.py`. "All product cost prices, selling prices, bill line items, tax amounts, and Khata balances are stored as pure integers representing paise (e.g. ₹58.50 $\rightarrow$ `5850` paise). Decimal is only used transiently when multiplying by fractional quantities (like `2.5 kg`)."

---

### Q7: "How do you handle the intra-state GST CGST/SGST split when the tax amount yields an odd number of paise?"

> **What the interviewer is probing for:**  
> Real Indian GST accounting knowledge! If tax is 15 paise, CGST is 7.5p and SGST is 7.5p. You can't charge half a paise!

#### 💬 Your Answer (Talking Points):
- Point to `services/gst.py`:
  ```python
  gst_total = int((Decimal(taxable_paise) * Decimal(gst_percent) / Decimal(100)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
  cgst = gst_total // 2
  sgst = gst_total - cgst
  ```
- "I calculate total GST rounded to integer paise using `ROUND_HALF_UP`. Then CGST gets `gst_total // 2` (the floor), and SGST gets the remainder `gst_total - cgst`. This guarantees that `CGST + SGST` **always foots 100% exactly** to total GST, preventing 1-paise rounding discrepancies on PDF tax invoices."

---

### Q8: "If I change the selling price of Aashirvaad Atta today, will past bills or PDF invoices generated for old sales change?"

> **What the interviewer is probing for:**  
> Database normalization vs Snapshotting for historical audit trails.

#### 💬 Your Answer (Talking Points):
- Point to `db/models.py` (`BillItem`).
- "No, past invoices are immutable legal records. `BillItem` does not just store a foreign key to `Product`; it creates an immutable snapshot of `product_name_snapshot`, `hsn_code_snapshot`, `unit_price_paise`, and `gst_percent_snapshot` at the exact moment the line item is added."

---

## 4. LLM Reliability, Guardrails & Error Handling

### Q9: "Sometimes models emit pseudo-code text like `<function=finalize_bill>{...}</function>` instead of using the real tool calling API. How do you handle this?"

> **What the interviewer is probing for:**  
> Real-world experience with LLM edge cases and model failures!

#### 💬 Your Answer (Talking Points):
- Point to `app.py` and `_run_agent_with_retry`.
- "Some smaller or open-source models (or even Gemini on occasion) write out fake tool call syntax in plain text. I wrote a regex `FAKE_TOOL_CALL_RE = re.compile(r"<function[=_]\w+")` in `app.py`. When a response matches this pattern, the application intercepts it, discards the attempt, and retries up to `MAX_FAKE_CALL_RETRIES` times. If it still fails, it strips the raw code and returns a clean fallback apology."

---

### Q10: "How do you enforce business guardrails (e.g. refusing to sell below cost price or settling a Khata that doesn't exist)?"

> **What the interviewer is probing for:**  
> Prompt engineering vs Hard Code Guardrails.

#### 💬 Your Answer (Talking Points):
- "We don't rely on system prompt instructions like *'Please don't sell below cost'*, because LLMs can be jailbroken or hallucinate."
- "Guardrails live strictly in `services/`:
  1. **Below-cost pricing:** In `tools/products.py`, if `selling_price < cost_price`, it raises `ModelRetry("Selling price cannot be less than cost price")`.
  2. **Phantom Khata settlement:** In `services/khata_engine.py`, if `record_payment` is called for a customer without an existing ledger, it raises `KhataNotFoundError` (`ModelRetry`), refusing to process payments for unknown customers."
- "Because these raise `ModelRetry`, the model gets an immediate refusal feedback loop, allowing it to explain the refusal gracefully to the shopkeeper in plain English."

---

## 5. Memory, State & Production Scalability

### Q11: "When the user types `/new` in Telegram, conversation history is cleared. How do owner preferences (like shop name, GSTIN, default payment method) survive?"

> **What the interviewer is probing for:**  
> In-memory context vs Durable Application Memory.

#### 💬 Your Answer (Talking Points):
- Point to `prompts/system_prompt.py` and `services/memory.py`.
- "I separate **Conversation Continuity** (short-term chat history) from **Store Memory** (durable preferences)."
- "Standing preferences are stored in SQLite in a `Preference` table (id=1). On **every single agent turn**, `build_system_prompt(session)` reads the DB fresh and injects the preferences directly into the system prompt."
- "When `/new` is issued in Telegram, `CHAT_HISTORIES` dict is cleared, but the next turn immediately pulls active preferences from SQLite. Preferences survive `/new` commands and full server restarts."

---

### Q12: "Why do you limit conversation history to 3 turns in `app.py`? Doesn't that lose context?"

> **What the interviewer is probing for:**  
> Token cost management & state query design.

#### 💬 Your Answer (Talking Points):
- Point to `app.py`.
- "Every request already carries ~6-8k tokens in system instructions and 27 tool schemas. If message history grows unbounded, token costs compound exponentially every message."
- "Conversation history is strictly for immediate linguistic resolution (*'drop the butter'*, *'make it 6'*). For long-range state—such as *'which bill are we working on?'*—the tools query the DB directly (`get_open_bill`). We don't rely on LLM memory to track database state."

---

### Q13: "If this bot scaled from 1 Kirana store to 10,000 stores across India, what would you change in the architecture?"

> **What the interviewer is probing for:**  
> Senior System Design & Scalability vision.

#### 💬 Your Answer (Talking Points):
1. **Database:** "Migrate from single-file SQLite to **PostgreSQL** with Row-Level Security (RLS) or tenant schema isolation per `store_id`."
2. **Session & History Storage:** "Move `CHAT_HISTORIES` out of in-memory Python dictionaries into **Redis** with TTL expiry."
3. **Queueing & Worker Pools:** "Offload heavy document generation (ReportLab PDF invoices and python-pptx sales decks) to **Celery / Redis Queue (RQ)** background workers so Telegram webhook responses stay under 500ms."
4. **Tool Execution Locking:** "Replace SQLite locks with Redis distributed locks (`redlock`) keyed per `(store_id, product_id)` during billing finalization."

---

## 6. Hardcore Technical & Low-Level Python/SQL Questions

### Q14: "In `agent.py`, why did you wrap all tools with `sequential=True`? What happens at the thread / DB level if you remove it?"

> **What the interviewer is probing for:**  
> Deep knowledge of Python async/threading, PydanticAI internals, and SQLite thread-safety rules.

#### 💬 Your Answer (Talking Points):
- Point to `agent.py`.
- "Models like Gemini often output multiple tool calls in a single response payload (e.g. `add_item(sugar)` and `add_item(maggi)` together). By default, PydanticAI uses `anyio` thread worker pools to execute parallel tool calls concurrently across separate threads."
- "However, all tool calls in a single turn share one SQLAlchemy `Session` / `sqlite3` connection (`AgentDeps.session`). SQLite connections in Python are **not thread-safe** for concurrent operations across worker threads. Running parallel calls over one connection corrupts the SQLite handle (`sqlite3.ProgrammingError: bad parameter or other API misuse`)."
- "`sequential=True` forces PydanticAI to execute tool calls serially on a single thread. This guarantees database thread-safety and logical ordering (e.g., item 2 calculates totals based on item 1's committed subtotal)."

---

### Q15: "In `billing_engine.py`, why do you convert quantities using `Decimal(str(qty))` instead of passing `Decimal(qty)` directly?"

> **What the interviewer is probing for:**  
> Precision Python typing & float-to-Decimal conversion traps.

#### 💬 Your Answer (Talking Points):
- Point to `services/billing_engine.py`.
- "The LLM framework deserializes tool JSON arguments into Python floats (e.g., `qty = 2.5`)."
- "If you instantiate `Decimal(2.5)` directly from a float, Python converts the raw binary IEEE 754 float, yielding `Decimal('2.500000000000000444089209850062616169452667236328125')`."
- "By converting via `Decimal(str(qty))`, it parses the string `'2.5'` cleanly into exact `Decimal('2.5')`, keeping DB computations mathematically exact."

---

### Q16: "What happens to the database session if the LLM provider throws a `429 Rate Limit` error halfway through a turn after 2 tools have already executed?"

> **What the interviewer is probing for:**  
> Database session management & transaction boundaries under async retries.

#### 💬 Your Answer (Talking Points):
- Point to `app.py` `_run_agent_with_retry` and `session_scope()`.
- "In `app.py`, each turn runs inside a `session_scope()` context manager (`with session_scope() as session:`)."
- "If an LLM 429 `ModelHTTPError` occurs after 2 tool calls have executed in memory, the exception escapes the `with session_scope()` block. The context manager's `__exit__` catches the exception and executes `session.rollback()`."
- "This ensures **all partial state changes land atomically or not at all**. When the backoff timer retries the attempt (5s, 15s, 30s), it starts with a completely clean, uncorrupted database transaction."

---

### Q17: "Why did you call `matplotlib.use('Agg')` at the top of `tools/analytics.py` before importing `pyplot`?"

> **What the interviewer is probing for:**  
> Python GUI backend rendering behavior in headless server environments.

#### 💬 Your Answer (Talking Points):
- Point to `tools/analytics.py`.
- "By default, importing `matplotlib.pyplot` attempts to hook into an interactive desktop GUI backend (like Tkinter, Qt, or macOS Cocoa)."
- "In a server environment (or headless Telegram bot process), attempting to open a GUI window raises a `TclError: no display name` or crashes. Calling `matplotlib.use('Agg')` configures Matplotlib to run in headless, non-interactive mode using the Anti-Grain Geometry rasterization engine to write PNG chart files directly to disk."

---

### Q18: "Why is SQLite configured in Write-Ahead Logging (WAL) mode?"

> **What the interviewer is probing for:**  
> SQLite locking architecture & database performance tuning.

#### 💬 Your Answer (Talking Points):
- Point to `README.md` & `db/database.py`.
- "Standard SQLite uses rollback journal mode, which locks the entire database file for both reads and writes during a transaction."
- "Under WAL mode (`PRAGMA journal_mode=WAL`), SQLite writes changes to a separate `.db-wal` log file. This allows **concurrent readers without blocking writers**, and **writers without blocking readers**. Combined with `PRAGMA busy_timeout=5000`, write lock contention under simultaneous Telegram updates is handled gracefully without DB lock errors."

---

## 7. Quick Cheat Sheet of Your Codebase

When the interviewer asks *"Where is X implemented?"*, here is your instant reference map:

| Feature / Hard Part | File Path | Key Function / Line |
|---|---|---|
| **Agent Definition & Tools** | `agent.py` | `store_agent = Agent(...)` (L185), `sequential=True` (L188) |
| **Telegram Bot Entrypoint & History** | `app.py` | `handle_message()` (L172), `MAX_HISTORY_TURNS = 3` |
| **Atomic Oversell Guard** | `services/stock_engine.py` | `decrement_stock()` (L36) |
| **Idempotency (Telegram & Billing)** | `services/idempotency.py` & `services/billing_engine.py` | `claim_update()` & `finalize_bill()` (L154) |
| **Integer Paise & GST Math** | `services/gst.py` | `split_gst_paise()` (L13) |
| **Khata Business Rules** | `services/khata_engine.py` | `record_payment()` (L46) |
| **Durable Memory & Preferences** | `services/memory.py` & `prompts/system_prompt.py` | `build_system_prompt()` (L34) |
| **PDF Invoice Generation** | `tools/invoice.py` | `generate_invoice_pdf()` (L16) |
| **PPTX Sales Deck Generation** | `tools/analytics.py` | `generate_sales_ppt()` (L94), `matplotlib.use('Agg')` (L14) |
| **Database Schema** | `db/models.py` | `Product`, `Bill`, `BillItem`, `Khata`, `Preference` |
