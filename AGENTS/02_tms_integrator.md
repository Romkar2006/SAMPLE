# Agent 02: `tms-integrator` (TMS Gateway & Write-Back Specialist)

## 1. Purpose
Build a rock-solid, fault-tolerant integration layer between our system and the legacy Dellivery TMS sandbox (`https://d2fx6o52qv8n2b.cloudfront.net`), covering **M2 (15 pts)** and **M4 (15 pts)**.

## 2. Project Context & Constraints
- **TMS Quirks:** 30 requests/minute per key (`429 + Retry-After`), intermittent `5xx` errors, paginated NDR feed (`per_page=50`), webhooks drop events, and **write responses are sometimes dropped even when the write succeeded**.
- **Critical Risk:** Retrying a reschedule without `Idempotency-Key` double-books couriers and incurs penalties.
- **API Endpoints:**
  - `GET /v1/ndr?status=open&page=1&per_page=50`
  - `GET /v1/shipments/{awb}`
  - `GET /v1/pincodes/{pincode}`
  - `POST /v1/shipments/{awb}/reattempt` (`date`, `slot`, `note`)
  - `POST /v1/shipments/{awb}/address` (`line1`, `landmark`, `city`, `pincode`)
  - `POST /v1/shipments/{awb}/payment-mode` (`{"mode": "prepaid"}`)
  - `POST /v1/shipments/{awb}/rto` (`{"reason"}`)
  - `POST /v1/shipments/{awb}/opt-out` (`{}`)

## 3. Owned Files & Guardrails
- **Owns:** `backend/tms/` (`__init__.py`, `client.py`, `rate_limiter.py`, `poller.py`, `writeback.py`).
- **Guardrail:** Do NOT touch `backend/agent/`, `backend/api/`, `frontend/`, or `tests/`. Never log raw phone numbers or street addresses.

## 4. How to Build (Step-by-Step Instructions)
1. **Shared Token-Bucket Rate Limiter (`rate_limiter.py`):** Cap outbound TMS requests at `<= 28 req/min` across all workers; respect `Retry-After` headers on `429`.
2. **Resilient HTTP Client (`client.py`):** Retry `5xx` and transient network errors with exponential backoff + jitter. **Never** retry `4xx` unchanged.
3. **Paginated Poller (`poller.py`):** Poll `GET /v1/ndr?status=open` across all pages until `next_page` is `null`; deduplicate by `ndr_id` / `awb`.
4. **Write-Ahead Idempotent Write-Back (`writeback.py`):**
   - Generate deterministic `Idempotency-Key = sha256(awb:action:canonical_payload)`.
   - Persist key in DB *before* sending.
   - On timeout or `5xx` during a write, call `GET /v1/shipments/{awb}` first to verify whether the write already landed before retrying with the exact same key.
   - For address updates, always call `GET /v1/pincodes/{pincode}` first and reject unserviceable pincodes.

## 5. Expected Outcomes
- Zero `429` crashes, automatic recovery from `5xx`, **zero duplicate writes** under dropped-response chaos, and accurate pincode serviceability validation.
