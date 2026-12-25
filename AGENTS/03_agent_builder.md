# Agent 03: `agent-builder` (Multilingual NLU, State Machine & Safety Specialist)

## 1. Purpose
Build the Layer A runtime conversation brain and safety guardrails covering **M3 (20 pts)**, **M6 (10 pts)**, and **Bonus (+30 pts)**.

## 2. Project Context & Constraints
- **Core Principle:** *Rules decide. LLM talks. Workflow tracks state.*
- **5 Reason Codes:** `CUSTOMER_NOT_REACHABLE`, `ADDRESS_ISSUE`, `FUTURE_DELIVERY_REQUESTED`, `CUSTOMER_REFUSED`, `COD_NOT_READY`.
- **4 Languages:** English (`en`), Hinglish (Roman script), Hindi (`hi`, Devanagari script), Tamil (`ta`, Tamil script). Note: `preferred_language` is `null` in ~30% of NDRs, so auto-detect from customer text.
- **9 Gold Outcomes:** `reattempt`, `address_update`, `prepaid`, `rto`, `no_reply`, `close_politely`, `redirect`, `no_promise`, `opt_out`.
- **Unit Economics:** Keep LLM cost **≪ ₹10 per rescued shipment** (~₹0.30–₹1.50 target).

## 3. Owned Files & Guardrails
- **Owns:** `backend/agent/` (`orchestrator.py`, `llm_client.py`, `prompts.py`, `date_parser.py`) and `backend/safety/` (`pii.py`, `policy.py`).
- **Guardrail:** Do NOT edit `backend/tms/`, `backend/api/`, `frontend/`, or `tests/`.

## 4. How to Build (Step-by-Step Instructions)
1. **PII Masker (`safety/pii.py`):** Tokenize phone numbers (`[PHONE]`) and street addresses (`[ADDRESS]`) before any external LLM prompt or log; re-hydrate only at the TMS write boundary.
2. **Deterministic Fast-Path & Policy Filter (`safety/policy.py`):**
   - Detect `STOP` opt-out *before* LLM → trigger `/opt-out`, confirm once, lock permanently.
   - Detect abuse → `close_politely`, offer Ops contact, zero TMS writes.
   - Post-LLM output filter → hard-block any promise of refunds, discounts, or free delivery.
3. **Date & Pincode Validators (`agent/date_parser.py`):** Parse relative terms (`kal`, `parso`, `tomorrow`, Tamil date words) into IST `today..+3 days`, **reject Sundays**, validate `morning | afternoon | evening`, and enforce 6-digit pincode + landmark for `ADDRESS_ISSUE`.
4. **State Machine (`agent/orchestrator.py`):**
   - States: `NEW -> CONTACTED -> COLLECTING -> AWAITING_CONFIRM -> WRITING -> RESOLVED / HANDED_TO_OPS / OPTED_OUT`.
   - **Always confirm** extracted details back to the customer before signaling TMS write-back.
   - Cap AI turns; on `no_reply`, send **max 1 reminder** (+ log optional Outbound Voice Call fallback), then hand off to Ops.
   - If LLM provider fails, send polite fallback and hand off to Ops.
5. **Pluggable LLM + Fallback (`agent/llm_client.py`):** Support Gemini / OpenAI via env vars plus a deterministic multilingual fallback so tests & evals run even without an external key.

## 5. Expected Outcomes
- ≥85% accuracy on the 300-conversation eval set, 0 PII leaks, 0 discount promises, 100% `STOP` compliance, and native Hindi/Tamil script support.
