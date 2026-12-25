---
name: tms-resilience
description: Build and verify the rate-limited, retry-safe, idempotent TMS integration and write-back layer (M2 + M4).
---

# Skill: TMS Resilience & Idempotent Write-Back

## Trigger
Use when implementing or modifying `backend/tms/` or any call to the Dellivery TMS sandbox.

## Rules & Guardrails
1. **Rate Limiting:** Enforce a shared token bucket at `<= 28 req/min` (under the 30 req/min TMS cap). Honor `Retry-After` headers on `429`.
2. **Polling First:** Poll `GET /v1/ndr?status=open&page=1&per_page=50` to completion (`next_page == null`); treat webhooks as an optional fast path only.
3. **Write-Ahead Idempotency:** Persist `Idempotency-Key` (`sha256(awb:action:canonical_payload)`) in SQLite *before* sending any `POST` write (`/reattempt`, `/address`, `/payment-mode`, `/rto`, `/opt-out`).
4. **Dropped Response & 5xx Recovery:** On `5xx` or network timeout during a write, call `GET /v1/shipments/{awb}` first to check if the write landed before retrying with the exact same `Idempotency-Key`. Never retry `4xx` unchanged.
5. **Pre-Write Pincode Check:** Always call `GET /v1/pincodes/{pincode}` before `POST /v1/shipments/{awb}/address`.
