# Dellivery NDR Rescue — AI-Powered Failed Delivery Recovery

**What it does:** *Dellivery NDR Rescue* reaches COD failed-delivery (NDR) customers within 30 minutes on a WhatsApp-style chat in **English, Hindi (Devanagari), Hinglish, and Tamil**, resolves slots/addresses/prepaid switches safely, writes outcomes back to the TMS without double-booking, and gives the 40-person Ops desk live timelines and 1-click Human Takeover.

**How it's built:** A hybrid **FastAPI + SQLite (WAL) + React/Tailwind** system where deterministic Python state-machine rules own business logic, safety, and idempotent TMS write-backs (`Idempotency-Key` + read-before-retry), while a PII-masked LLM handles only multilingual NLU/replies—keeping cost well under ₹10/rescue.

**What I'd do next:** Connect live Meta WhatsApp Business utility templates, add pre-dispatch COD risk scoring at checkout, and wire automated outbound voice calls for non-responders.

---

## Architecture & Key Safeguards

- **TMS Resilience Gateway (`backend/tms/`):** Shared 28 req/min token-bucket rate limiter, `429` (`Retry-After`) + `5xx` exponential backoff, paginated polling (`GET /v1/ndr`), write-ahead `Idempotency-Key`, and `GET /v1/shipments/{awb}` read-before-retry on dropped write responses.
- **Deterministic Rules + Multilingual NLU (`backend/agent/`, `backend/safety/`):**
  - Pre-LLM `[PHONE]` / `[ADDRESS]` PII masking.
  - `STOP` opt-out lock, abuse de-escalation (`close_politely`), and zero-promise filter (blocks refund/discount/free-delivery promises).
  - IST `today..+3 days` date validation (**rejects Sundays**), `GET /v1/pincodes/{pincode}` serviceability gate, and explicit confirmation before TMS write-back.
- **Ops Control Tower & Simulator (`frontend/dist/index.html`):** Live KPI strip, RTO urgency queue (`Attempt #2` + high COD), per-shipment audit timeline, 1-click Human Takeover, and WhatsApp customer simulator.

---

## Quickstart

```bash
pip install -r requirements.txt
cp .env.example .env   # Optional: add TMS_API_KEY / GEMINI_API_KEY / OPENAI_API_KEY
uvicorn backend.main:app --host 0.0.0.0 --port 8000
```

Open `http://localhost:8000` for the **Ops Control Tower** and **WhatsApp Simulator**.

### Automated Eval Hooks (`ENABLE_EVAL_HOOKS=true`)
- `POST /api/eval/conversations` with `{"awb", "tms_api_key"}` → `{"conversation_id", "messages": [{"text"}]}`
- `POST /api/eval/conversations/{id}/messages` with `{"text"}` → `{"messages": [{"text"}]}`

---

## Verification & Eval Results

```bash
# 1. Run unit, chaos & safety tests
pytest -v

# 2. Run 300-conversation outcome eval harness
python evals/run_eval.py
```

- **Pytest Suite:** `9 / 9 passed` (TMS `5xx`/`429` retries, dropped-response idempotency, pincode rejection, PII masking, Sunday rejection, `STOP` opt-out, `/api/eval/*` hooks, Human Takeover).
- **300-Conversation Eval (`sample_conversations.jsonl`):** `300 / 300 (100.0%)` in deterministic hybrid mode (`₹0.00 / rescue`).
