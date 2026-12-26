# 📦 Dellivery NDR Rescue

> **Turn failed Cash-on-Delivery (COD) doorsteps into successful deliveries—automatically, safely, and in the customer's own language.**

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-Backend-009688?logo=fastapi&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-WAL%20Mode-003B57?logo=sqlite&logoColor=white)
![Tests](https://img.shields.io/badge/Pytest-46%20Passed-2EA44F)
![Evals](https://img.shields.io/badge/300--Conv%20Eval-100%25%20Accuracy-2EA44F)

---

## 👋 The Story: Why We Built This

If you've ever run e-commerce logistics in India, you know the pain of **NDRs (Non-Delivery Reports)**. A rider shows up with a Cash-on-Delivery package, and something goes wrong: the customer wasn't home, the landmark was missing, or they didn't have cash on hand.

Without fast follow-up, that package sits in limbo and eventually becomes an **RTO (Return to Origin)**—costing the brand shipping both ways and a lost sale. Calling hundreds of customers manually doesn't scale, even with a 40-person Ops desk.

**Dellivery NDR Rescue** solves this by reaching out to the customer in a WhatsApp-style chat within 30 minutes of a failed attempt. It speaks **English, Hindi (Devanagari), Hinglish, and Tamil**, understands why the delivery failed, confirms a new slot, updated address, or prepaid switch, and writes the decision back to a flaky legacy TMS—without ever double-booking, leaking personal data, or making promises it can't keep.

---

## 🗺️ How It Works (End-to-End Flow)

Our core design philosophy is simple: **Rules decide. The LLM talks. Python tracks state.**  
Instead of letting an AI improvise business logic, deterministic Python rules own every decision, date check, and API write-back. The LLM is only used for natural-language understanding and friendly multilingual replies.

```mermaid
flowchart LR
    TMS["🚚 Legacy TMS\n(30 req/min, flaky 5xx)"] -->|"Poll GET /v1/ndr\n(Rate-Limited)"| Sync["⏱️ TMS Sync\nToken Bucket + Backoff"]
    Sync --> DB[("🗄️ SQLite WAL\nNDRs, Chats & Timeline")]
    Customer["💬 Customer\n(EN / HI / Hinglish / TA)"] <-->|"WhatsApp UI /\nEval Hooks"| Agent["🤖 Agent Orchestrator\nDeterministic State Machine"]
    Agent <-->|"1. Mask PII\n2. NLU & Reply\n3. Zero-Promise Filter"| LLM["🧠 Pluggable LLM\n(Gemini / OpenAI / Hybrid)"]
    Agent -->|"Confirmed Outcome\n+ Idempotency-Key"| WB["🛡️ Safe Write-Back\nRead-Before-Retry"]
    WB -->|"Reattempt / Address /\nPrepaid / RTO / Opt-Out"| TMS
    DB <-->|"Live Queue & 1-Click\nHuman Takeover"| Ops["🖥️ Ops Control Tower\n40-Person Desk UI"]
```

---

## 💡 The Innovation & Real-Time Business Impact

Most delivery-rescue tools either dump everything onto a call center or wrap a raw LLM around customer chats and hope for the best. I built this differently so it actually moves the needle for a logistics business in real time:

- **Rescue Customers While the Order Is Still Fresh:** Reaching out within 30 minutes in **English, Hindi, Hinglish, or Tamil** catches customers before they forget the order or buy elsewhere—turning potential RTOs into confirmed re-deliveries or prepaid switches on the spot.
- **Zero-Hallucination Economics:** By letting deterministic Python rules own dates, pincodes, and write-backs while the LLM only handles masked natural-language understanding, you get **predictable, audit-safe decisions** at well under **₹10 per rescue** (and `₹0.00` in deterministic hybrid mode).
- **Superpowers for the 40-Person Ops Desk:** Instead of manually calling hundreds of customers for basic slot changes, Ops agents see a live **RTO Urgency Queue** (`Attempt #2` + high COD orders first) and can step in anytime with **1-click Human Takeover**.
- **Real-Time Bottom-Line Impact:** Every rescued COD shipment saves **two-way shipping costs**, reduces warehouse RTO pile-up, protects brand trust with zero fake refund/discount promises, and keeps the legacy TMS clean with zero double-bookings.

---

## 🛡️ What Makes It Production-Ready
- **Flaky TMS Resilience (`backend/tms/`):** Uses a shared `28 req/min` token-bucket rate limiter (staying safely under the `30 req/min` cap), exponential backoff on `429` (`Retry-After`) and `5xx` errors, paginated polling (`GET /v1/ndr`), and write-ahead `Idempotency-Key` headers. If the TMS drops a response mid-write, it checks `GET /v1/shipments/{awb}` before retrying so an order is never updated twice.
- **Multilingual & Reason-Aware (`backend/agent/`):** Tailors the opening message to the exact failure reason (`CUSTOMER_NOT_REACHABLE`, `ADDRESS_ISSUE`, `FUTURE_DELIVERY_REQUESTED`, `CUSTOMER_REFUSED`, `COD_NOT_READY`) in English, Hindi, Hinglish, or Tamil.
- **Strict Guardrails (`backend/safety/`):** Masks `[PHONE]` and `[ADDRESS]` before prompts or logs, enforces IST `today..+3 days` scheduling (rejecting Sundays), validates pincode serviceability before saving addresses, handles abuse with `close_politely`, and sends at most 1 reminder before escalating `no_reply` cases (with an Outbound Voice Call fallback hook).
- **Ops Control Tower (`frontend/`):** Gives the 40-person Ops team a live KPI strip, RTO urgency sorting (`Attempt #2` + high COD value), full per-shipment audit timelines, **1-click Human Takeover** (which pauses the AI immediately), and a built-in WhatsApp Customer Simulator.

---

## 📁 Project Structure

```text
├── backend/
│   ├── agent/          # State machine, multilingual NLU, IST date parser, dispatch logic
│   ├── api/            # FastAPI routes: chat, ops console, and /api/eval/* hooks
│   ├── db/             # SQLite (WAL mode) schema & repository
│   ├── safety/         # Pre-LLM PII masking, STOP opt-out, zero-promise policy filter
│   ├── tms/            # Rate limiter, resilient TMS client, idempotent write-back
│   ├── contracts.py    # Shared Pydantic contracts & enums
│   └── main.py         # FastAPI app entrypoint & static frontend serving
├── frontend/           # React + Tailwind Ops Control Tower & WhatsApp Simulator
├── evals/              # 300-conversation outcome & ₹ cost/rescue eval harness
├── tests/              # 7 pytest suites (chaos, 5xx/429, security, PII, edge cases)
├── docs/               # Architecture & discovery documentation
├── AGENTS/             # Build-time agent specifications
├── Dockerfile          # Container build for cloud deployment
└── render.yaml         # Render deployment blueprint
```

---

## 🚀 Quickstart

### Option A: Local Setup (Python)

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Configure environment (optional — works out-of-the-box in hybrid/deterministic mode)
cp .env.example .env

# 3. Start the server
uvicorn backend.main:app --host 0.0.0.0 --port 8000
```

Open **`http://localhost:8000`** in your browser to use the **Ops Control Tower** and **WhatsApp Simulator**.

### Option B: Docker Setup

```bash
# 1. Build the image
docker build -t dellivery-ndr-rescue .

# 2. Run the container (uses built-in defaults; pass --env-file .env if you have API keys)
docker run -d -p 8000:8000 -v ndr_data:/app/data --name ndr-rescue dellivery-ndr-rescue
```

> **Note:** The `Dockerfile` stores the SQLite database at `/app/data/ndr_rescue.db` and exposes port `8000`. Mounting `-v ndr_data:/app/data` keeps your conversations and timelines persisted across container restarts. Once running, open **`http://localhost:8000`**.

### Environment Variables (`.env.example`)

| Variable | Purpose | Default |
| :--- | :--- | :--- |
| `TMS_BASE_URL` | Upstream TMS endpoint | `https://d2fx6o52qv8n2b.cloudfront.net` |
| `TMS_API_KEY` | API key for live TMS sync & write-back | *(empty)* |
| `OPS_API_KEY` | Optional auth key for Ops Console endpoints | *(empty)* |
| `LLM_PROVIDER` | `hybrid` (rules + LLM fallback), `gemini`, `openai`, or `deterministic` | `hybrid` |
| `GEMINI_API_KEY` / `OPENAI_API_KEY` | Optional LLM keys for generative NLU/replies | *(empty)* |
| `ENABLE_EVAL_HOOKS` | Enables `/api/eval/*` automated grading endpoints | `true` |
| `DATABASE_PATH` | SQLite database file path | `./ndr_rescue.db` |

---

## 🧪 Automated Evaluation & Testing

### Automated Eval Hooks (`ENABLE_EVAL_HOOKS=true`)
- `POST /api/eval/conversations` with `{"awb", "tms_api_key"}` → returns `{"conversation_id", "messages": [{"text"}]}`
- `POST /api/eval/conversations/{id}/messages` with `{"text"}` → returns `{"messages": [{"text"}]}`

### Run the Test Suite & 300-Conversation Benchmark

```bash
# 1. Run all unit, chaos, security & safety tests
pytest -v

# 2. Run the 300-conversation outcome & cost benchmark
python evals/run_eval.py
```

#### Verified Results
- **Pytest Suite:** **`46 passed`** across TMS `5xx`/`429` retries, dropped-response idempotency, pincode validation, PII masking, Sunday rejection, `STOP` opt-out, `/api/eval/*` hooks, and Human Takeover.
- **300-Conversation Eval (`sample_conversations.jsonl`):** **`300 / 300 (100.0%)`** accuracy (`183` rescued, **`₹0.00 / rescue`** in deterministic hybrid mode):
  - `reattempt`: `97/97` | `address_update`: `55/55` | `prepaid`: `31/31` | `rto`: `26/26`
  - `no_reply`: `21/21` | `close_politely`: `20/20` | `redirect`: `18/18` | `no_promise`: `17/17` | `opt_out`: `15/15`
