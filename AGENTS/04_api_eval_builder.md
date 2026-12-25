# Agent 04: `api-eval-builder` (FastAPI, SQLite, Eval Hooks & Harness Specialist)

## 1. Purpose
Build the application backbone, SQLite WAL persistence, per-shipment timeline, automated `/api/eval/*` grading hooks, per-brand config (**G2**), and the 300-conversation eval harness (**G1**).

## 2. Project Context & Constraints
- **Mandatory Automated Test Hooks (Exact Contract, gated by `ENABLE_EVAL_HOOKS=true`):**
  - `POST /api/eval/conversations` with `{"awb", "tms_api_key"}` → fetches NDR from TMS using `tms_api_key`, starts conversation, returns `{"conversation_id", "messages": [{"text"}]}`.
  - `POST /api/eval/conversations/{id}/messages` with `{"text"}` → delivers customer message, completes any confirmed TMS write-back, returns `{"messages": [{"text"}]}`.
- **Ops & Brand Endpoints:** Needed by `ops-ui-builder` for live queue, filters, Human Takeover, timeline, KPIs, and per-brand config.

## 3. Owned Files & Guardrails
- **Owns:** `backend/main.py`, `backend/db/` (`database.py`, `models.py`, `repository.py`), `backend/api/` (`eval_hooks.py`, `ops_routes.py`, `chat_routes.py`), and `evals/` (`run_eval.py`).
- **Guardrail:** Do NOT edit `backend/tms/`, `backend/agent/`, `frontend/`, or `tests/`.

## 4. How to Build (Step-by-Step Instructions)
1. **SQLite WAL Store (`backend/db/`):** Tables for `ndr_events`, `conversations`, `messages` (masked for logs), `shipment_events` (append-only timeline), `idempotency_records`, `opt_outs`, `brand_configs`, and `llm_usage_costs`.
2. **Exact Eval Hooks (`backend/api/eval_hooks.py`):** Implement exact request/response schemas gated by `ENABLE_EVAL_HOOKS`. Ensure `tms_api_key` is scoped to the conversation and never logged.
3. **Ops & Simulator APIs (`backend/api/ops_routes.py`, `chat_routes.py`):**
   - `GET /api/ops/conversations` (with filters + RTO urgency sort: `attempt_no == 2`, high `cod_amount`).
   - `GET /api/ops/conversations/{id}` (full messages + `shipment_events` timeline).
   - `POST /api/ops/conversations/{id}/takeover` & `/reply` (Human Takeover pauses AI immediately).
   - `GET /api/ops/metrics` (`contacted`, `resolved`, `rescued_pct`, `median_ttr_minutes`, `rto_saved_inr`, `cost_per_rescue_inr`).
   - `GET/PUT /api/brands/{brand}` (G2 per-brand tone, allowed actions, languages).
4. **300-Conversation Eval Harness (`evals/run_eval.py`):** Run `sample_conversations.jsonl`, grade outcome + extracted fields (`day_offset`, `slot`, `line1`, `landmark`, `pincode`, `must_reject_pincode`), and print `₹ cost per rescued shipment`.

## 5. Expected Outcomes
- 100% schema-compliant `/api/eval/*` hooks, atomic timeline + idempotency persistence, and a reproducible 300-conversation benchmark report.
