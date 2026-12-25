# System Architecture & Multi-Agent Build Blueprint — Dellivery NDR Rescue

## 1. Architectural Philosophy: Two-Layer Separation

To hit **130/130 evaluation points**, keep unit economics **≪ ₹10 per rescued shipment**, and ship a production-grade system in 5 days, we strictly separate **Layer A (Product Runtime)** from **Layer B (Build-Time Multi-Agent Orchestrator)**:

* **Layer A (Product Runtime — Lean & Deterministic):** *Rules decide. LLM talks. Workflow tracks state.* There is no bloated multi-agent supervisor at runtime. Deterministic Python state-machine code is the supervisor; a lightweight LLM is invoked *only* for natural-language understanding and multilingual response generation after PII masking.
* **Layer B (Build-Time — 6-Agent Software Factory):** A Lead/Manager agent + 5 isolated Specialist agents (including a **Fresh Tester** with zero implementation context) build, verify, and harden each module in parallel behind strict folder boundaries, contract locks, and per-agent guardrails.

---

## 2. Tech Stack & Rationale

| Layer | Choice | Why (5-Day FDE & Production Trade-off) |
| :--- | :--- | :--- |
| **Backend & Orchestrator** | **Python 3.11+ / FastAPI** | Async HTTP (`httpx`), Pydantic v2 structured validation, native LLM SDKs, and the 300-conversation eval harness in one unified codebase. |
| **State & Audit Store** | **SQLite (WAL Mode)** | Zero-ops single-file persistence, atomic transactions for idempotency keys and `shipment_events` audit timelines, effortless cloud deployment. |
| **AI & Multilingual** | **Hybrid Deterministic + Pluggable LLM (Gemini Flash / OpenAI-compatible)** | Deterministic rules handle `STOP`, confirmations, abuse, IST dates, and pincodes at **₹0**; compact LLM calls handle Hinglish/Hindi/Tamil extraction (~₹0.30–₹1.50/rescue). Includes a zero-cost deterministic fallback for offline/CI runs. |
| **Ops Console & Chat UI** | **React + Vite + Tailwind CSS** | Fast, responsive WhatsApp-style customer simulator + Ops Control Tower served directly by FastAPI on a single public URL. |
| **Testing & Evals** | **Pytest + 300-Conv Eval Harness** | Automated unit/chaos tests (simulated 500s, dropped responses, 429s) + full 300-conversation accuracy & ₹ cost benchmark. |

---

## 3. Layer A: Product Runtime Architecture

```mermaid
flowchart LR
    TMS["Legacy TMS Sandbox\n(30 req/min, flaky 5xx)"] -->|"Poll GET /v1/ndr\n+ Optional Webhook"| Sync["TMS Sync Worker\n(Rate Limiter + Backoff)"]
    Sync --> DB[("SQLite WAL\nNDRs, Chats, Timeline, Idempotency")]
    Channel["Customer Channel\n(WhatsApp Web UI +\n/api/eval/conversations)"] <-->|"Messages"| Orch["Agent Orchestrator\n(Deterministic State Machine)"]
    Orch <-->|"1. Mask PII\n2. NLU / Reply\n3. Policy Filter"| LLM["Pluggable LLM\n(or Local Fallback)"]
    Orch -->|"Validated Outcome\n+ Idempotency-Key"| WB["Safe Write-Back\n(Read-Before-Retry)"]
    WB -->|"POST /reattempt, /address,\n/payment-mode, /rto, /opt-out"| TMS
    DB <-->|"Live Queue, Takeover,\nKPIs, Cost/Rescue"| Ops["Ops Console\n(40-Person Desk UI)"]
```

### 3.1 Core Runtime Workflow & State Machine

1. **Ingestion (`TMS Sync`):** Polls `GET /v1/ndr?status=open&per_page=50` (since webhooks drop events) using a token-bucket rate limiter (≤28 req/min) and exponential backoff on `429`/`5xx`.
2. **Initialization (`Reason-Aware Opener`):** Creates a conversation in the customer's language (`en`, `hi` Devanagari, `hinglish`, `ta` Tamil) tailored to the `reason_code` (`CUSTOMER_NOT_REACHABLE`, `ADDRESS_ISSUE`, `FUTURE_DELIVERY_REQUESTED`, `CUSTOMER_REFUSED`, `COD_NOT_READY`).
3. **PII Masking & Policy Gate (`Safety Layer`):**
   - **Pre-LLM:** Masks phone numbers (`[PHONE]`) and street addresses (`[ADDRESS]`) before any external prompt or log.
   - **Deterministic Fast-Path:** Checks `STOP` (immediate `/opt-out` + lock), abuse (`close_politely`, no write-back), and confirmation turns (`"Yes, correct"`, `"Haan sahi hai"`, `"हाँ, सही है"`, `"ஆம், சரி"`).
   - **Post-LLM:** Blocks any promise of refunds, discounts, or free delivery.
4. **Domain Validation (`Guardrails`):**
   - **Re-attempt:** Enforces IST date `today` to `+3 days`, **rejects Sundays**, enforces `morning | afternoon | evening`.
   - **Address Update:** Enforces 6-digit pincode + `line1` + `landmark`, and calls `GET /v1/pincodes/{pincode}` **before** writing.
5. **Confirmation & Idempotent Write-Back:**
   - Agent **always confirms** the structured outcome back to the customer before writing to TMS.
   - Write-back sends `Idempotency-Key: sha256(awb:action:canonical_payload)`. If the TMS drops the response or returns `5xx`, the client retries with the same key and verifies state via `GET /v1/shipments/{awb}`.
6. **No-Reply & Human Takeover:**
   - On `no_reply`, sends **max 1 reminder**, logs an optional **Outbound Voice Call** fallback event, and escalates to `ESCALATED_OPS`.
   - Ops agents can click **Human Takeover** in the Ops Console at any time, pausing the AI immediately.

### 3.2 Automated Evaluation Hooks (Exact Contract)
Gated by `ENABLE_EVAL_HOOKS=true`:
- `POST /api/eval/conversations` with `{"awb", "tms_api_key"}` → fetches NDR from TMS using `tms_api_key`, initializes conversation, returns `{"conversation_id", "messages": [{"text"}]}`.
- `POST /api/eval/conversations/{id}/messages` with `{"text"}` → processes customer turn, executes any confirmed TMS write-back, returns `{"messages": [{"text"}]}`.

---

## 4. Layer B: 6-Agent Build Orchestrator & Guardrails

| Agent | Role & Layer | Owned Folder(s) | Scoring Points | Guardrails & Pre-Merge Eval |
| :--- | :--- | :--- | :---: | :--- |
| **`fde-lead`** | **Lead / Manager** | `docs/`, `backend/contracts.py`, root config | **10 pts (M1)** | Verifies cross-file contracts, security/PII plans, and `fresh-tester` sign-off before advancing phases. |
| **`tms-integrator`** | **TMS & Write-Back Specialist** | `backend/tms/` | **30 pts (M2 + M4)** | Must pass rate-limit (30 rpm), 5xx retry, dropped-response idempotency, and pincode check unit tests. Cannot edit `agent/` or `frontend/`. |
| **`agent-builder`** | **NLU, Safety & State Machine Specialist** | `backend/agent/`, `backend/safety/` | **30 pts (M3 + M6) + 30 Bonus** | Zero PII in prompts/logs, zero discount promises, 100% `STOP` opt-out, Sunday/pincode rejection, EN/HI/Hinglish/TA support. |
| **`api-eval-builder`** | **API, Hooks, Brand Config & Eval Specialist** | `backend/api/`, `backend/db/`, `evals/` | **G1 + G2 + Hooks** | Exact `/api/eval/*` schema compliance, 300-conversation eval accuracy ≥85%, ₹ cost/rescue < ₹10. |
| **`ops-ui-builder`** | **Ops Console & Chat UI Specialist** | `frontend/` | **15 pts (M5)** | Live queue + urgency sort, filters, timeline view, 1-click Human Takeover, WhatsApp simulator, live KPI cards. |
| **`fresh-tester`** | **Isolated Fresh QA & Security Verifier** | `tests/` | **15 pts (Engineering)** | **Zero shared context** with builders. Audits contracts, runs chaos/5xx/PII-leak/abuse tests, and blocks phase completion on any failure. |

---

## 5. Requirement-to-Architecture Traceability (130 / 130 Points)

- **M1 Discovery (`10 pts`):** `docs/discovery.md` (completed, ≤2 pages).
- **M2 TMS Integration (`15 pts`):** `backend/tms/client.py` (token-bucket, backoff, pagination, `Idempotency-Key`).
- **M3 Conversation Agent (`20 pts`):** `backend/agent/orchestrator.py` (5 reason codes, 4 languages, confirmation loop, 1 reminder, polite close).
- **M4 Write-Back & Timeline (`15 pts`):** `backend/tms/writeback.py` + `shipment_events` table.
- **M5 Ops Console (`15 pts`):** `frontend/` (queue, filters, takeover, KPIs).
- **M6 Safety (`10 pts`):** `backend/safety/pii.py` + `backend/safety/policy.py` (PII mask, no promises, `STOP`).
- **Engineering (`15 pts`):** `tests/`, `README.md`, `Dockerfile` / live deployment.
- **Good to Have (`G1`, `G2`):** `evals/run_eval.py` (300 convs + ₹ cost/rescue) + per-brand config table.
- **Bonus (`+30 pts`):** Live pincode serviceability check, Devanagari Hindi & Tamil script replies, and Outbound Voice Call fallback trigger on `no_reply`.
