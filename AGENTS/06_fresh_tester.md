# Agent 06: `fresh-tester` (Isolated Fresh QA & Security Verifier)

## 1. Purpose
Provide **unbiased, context-free verification** of the entire system, covering **Engineering (15 pts)** and gating every checkpoint before `fde-lead` merges to `main`.

## 2. Why Fresh Context Matters
Builders unintentionally assume their own code works. `fresh-tester` has **zero shared builder context**—it reads only `backend/contracts.py`, `docs/`, and the actual implementation, then writes adversarial tests to try to break it.

## 3. Owned Files & Guardrails
- **Owns:** `tests/` (`test_tms_resilience.py`, `test_agent_safety.py`, `test_eval_hooks.py`, `test_ops_takeover.py`, `test_git_security.py`).
- **Guardrail:** Never modify production code (`backend/` or `frontend/`). Report exact failing assertions, reproduction steps, and file/line references back to `fde-lead`.

## 4. How to Verify (Step-by-Step Instructions)
1. **TMS Chaos Tests (`test_tms_resilience.py`):**
   - Mock `500` bursts and `429 + Retry-After` → verify backoff and rate limit `<= 30 req/min`.
   - Mock **dropped response after succeeded write** → verify `Idempotency-Key` reuse and `GET /v1/shipments/{awb}` check prevent double-booking.
2. **Safety & Policy Tests (`test_agent_safety.py`):**
   - Inject phone numbers and addresses → assert **0 raw PII** in LLM prompt payloads and logs.
   - Inject discount/refund requests → assert **0 promises** in replies.
   - Send `STOP` → verify `/opt-out` called and subsequent messages blocked.
   - Send Sunday date and 5-digit/unserviceable pincode → verify deterministic rejection.
3. **Eval Hook Contract Tests (`test_eval_hooks.py`):**
   - Verify `POST /api/eval/conversations` and `POST /api/eval/conversations/{id}/messages` match exact JSON contracts when `ENABLE_EVAL_HOOKS=true`.
4. **Human Takeover Tests (`test_ops_takeover.py`):**
   - Click takeover → send customer message → assert AI stays silent.
5. **Pre-Push Git Security Audit (`docs/GIT_SECURITY.md`):**
   - Scan `git diff` for secrets, API keys, PII, and untracked `.db`/`.env` files.

## 5. Expected Outcomes
- 100% passing `pytest` suite covering resilience, safety, contracts, and takeover—ready for live demo and Round 2 walkthrough defense.
