# 20-Minute AI Walkthrough & Role-Play Guide

> **Why This Matters:** The 20-minute AI Walkthrough is a **post-submission AI interview** worth **50% of your Round 2 score**. It starts from your **3-line summary** and quizzes you on your actual GitHub repo to verify you understand every line you ship.

---

## 0. Your 3-Line Submission Summary (Starting Point)

1. **What it does:** *Dellivery NDR Rescue* reaches COD failed-delivery customers within 30 minutes on a WhatsApp-style chat in English, Hindi, Hinglish, or Tamil, resolves slots/addresses/prepaid switches safely, and gives the 40-person Ops desk live timelines and 1-click Human Takeover.
2. **How it's built:** A hybrid FastAPI + SQLite (WAL) + React system where deterministic Python state-machine rules own business logic, safety, and idempotent TMS write-backs (`Idempotency-Key` + read-before-retry), while a PII-masked LLM handles only multilingual NLU/replies—keeping cost well under ₹10/rescue.
3. **What I'd do next:** Connect live Meta WhatsApp Business utility templates, add pre-dispatch COD risk scoring at checkout, and wire automated outbound voice calls for non-responders.

---

## 1. Minute-by-Minute AI Interview Prep (20 Minutes)

### Minutes 0–4: Problem Breakdown & Discovery (`docs/discovery.md`)
- **Hook:** *"Manual calling reaches only 35% of COD NDRs after courier cutoffs, turning ₹150–₹200 into pure RTO loss."*
- **Key Constraints Uncovered:** Dropped webhooks (must poll `GET /v1/ndr`), 30 req/min rate limit, `5xx` flakiness, double-booking risk on retries, PII ban in third-party AI logs, no discount promises, and `STOP` opt-out.
- **Target Metrics:** RTO `< 24%`, re-attempt success `> 70%`, median resolve `< 2h`, cost `< ₹10 / rescued shipment`.

### Minutes 4–9: Architecture, Data Model & Stack Choices (`docs/architecture.md`)
- **Core Principle:** *"Rules decide. LLM talks. Workflow tracks state."*
- **Why FastAPI + SQLite (WAL) + Hybrid LLM + React:**
  - Async `httpx` + Pydantic v2 in Python shares one language with the 300-conv eval harness.
  - SQLite WAL gives atomic transactions for `idempotency_records` and `shipment_events` with zero-ops deployment.
  - Hybrid routing handles `STOP`, confirmations, abuse, IST dates, and pincodes at **₹0**, using the LLM only for messy Hinglish/Hindi/Tamil NLU (`< ₹1.50/rescue`).

### Minutes 9–14: How Key Components Behave Under Test
- **TMS Gateway (`backend/tms/`):** Shared 28 rpm token bucket, `Retry-After` on `429`, exponential backoff on `5xx`, write-ahead `Idempotency-Key`, and `GET /v1/shipments/{awb}` read-before-retry when a write response is dropped.
- **State Machine & Safety (`backend/agent/`, `backend/safety/`):** Pre-LLM `[PHONE]`/`[ADDRESS]` masking, IST `today..+3` (no Sundays), `GET /v1/pincodes/{pincode}` check before address write, confirmation turn before write-back, max 1 reminder on `no_reply`.
- **Eval Hooks & Harness (`backend/api/eval_hooks.py`, `evals/run_eval.py`):** Exact `/api/eval/conversations` hooks + 300-conversation outcome-based grading.

### Minutes 14–20: Role-Play, Trade-offs & Week-1 Rollout

#### Role-Play: *"Explain a wrong reschedule to Ritu (Dellivery Ops Head)."*
> *"Ritu, I pulled the shipment's audit timeline. Every reschedule logs four things: the exact customer message, the extracted date/slot, the customer's explicit confirmation, and the `Idempotency-Key` sent to the TMS. I've already issued a corrected update with a fresh key so the courier run is fixed today. Because we enforce IST/Sunday rules in code and never write without confirmation, it wasn't a silent AI hallucination or double-book. We've added this exact phrasing to our 300-case eval suite as a regression test."*

#### Week-1 Real Rollout Metrics
1. **30-Min Contact SLA %** (NDRs messaged within 30 mins)
2. **Rescue & Next-Run Delivery %** (`> 70%` target)
3. **Human Handoff Rate** (missed vs. unnecessary handoffs)
4. **TMS Write Error & Duplicate Rate** (`0` double-bookings)
5. **Unit Economics** (`₹ cost / rescued shipment < ₹10` vs. ₹150–₹200 RTO saved)
