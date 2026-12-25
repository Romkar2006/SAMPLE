# Discovery Note — Dellivery NDR Rescue Pilot

**Author:** Forward Deployed Engineer  
**Stakeholders:** Ritu Malhotra (Head of Last-Mile Ops), Karan (TMS Engineering), Fatima (NDR Desk Lead)  
**Pilot Scope:** 5-day FDE build for Dellivery COD NDR rescue across 2,000 D2C brands

---

## 1. Users & Stakeholders

| Role | Who They Are | Needs & Pain Points |
| :--- | :--- | :--- |
| **End Customer** | COD shoppers across India (EN, HI, Hinglish, TA) | Missed calls, wrong/incomplete addresses, no cash on hand, or unwanted orders. Needs fast, polite WhatsApp-style resolution in their own language without spam. |
| **NDR Ops Agent** | 40-person Gurugram NDR desk (led by Fatima) | Currently calls from spreadsheets too late (35% reach). Needs a live console to monitor AI chats, see timelines, and click **Human Takeover** for escalations, abuse, or no-replies. |
| **Ops Head / Finance** | Ritu Malhotra & brand partners | Needs RTO rate down (<24%), re-attempt success up (>70%), median resolution <2h, and **cost per rescued shipment < ₹10**. |
| **TMS Engineering** | Karan & legacy TMS platform | Legacy API capped at **30 req/min**, returns intermittent 5xx, drops webhooks, and double-books couriers if writes lack `Idempotency-Key`. |

---

## 2. Today's Process vs. Target Process

- **Today (Manual):** Courier logs NDR → Ops desk exports spreadsheet → Agents manually dial customers hours later → Only ~35% reached → Cutoff missed → Shipment converts to RTO (costing brands ₹150–₹200 two-way freight).
- **Target (AI-First):** Poll TMS NDR feed reliably (`GET /v1/ndr`) → Trigger multilingual WhatsApp-style chat within 30 minutes → Diagnose reason code & collect structured fix → Confirm with customer → Validate pincode/date rules → Execute idempotent TMS write-back → Escalate exceptions to Ops Console.

---

## 3. Success Metrics (4-Week Pilot Targets)

| Metric | Baseline | 4-Week Target | Pilot Measurement |
| :--- | :---: | :---: | :--- |
| **Pilot RTO Rate** | 31% | **< 24%** | % of pilot NDRs converted to RTO vs. rescued |
| **Re-attempt Success Rate** | ~35% reach | **> 70%** | % of rescheduled/fixed NDRs delivered on next run |
| **Median Time to Resolve** | > 4 hours | **< 2 hours** | Time from NDR event creation to TMS write-back |
| **Cost per Rescued Shipment** | Manual labor | **< ₹10 / rescue** | Total LLM + messaging cost / rescued shipments |
| **Safety & Compliance** | Ad-hoc | **0 violations** | 0 PII leaks in LLM logs, 0 discount promises, 100% `STOP` opt-out |

---

## 4. Scope & Non-Scope

### In Scope (5-Day Pilot)
- **Resilient TMS Sync & Write-Back:** Paginated polling (`per_page=50`), token-bucket rate limiter (≤30 req/min), exponential backoff on `429`/`5xx`, deterministic `Idempotency-Key` on all writes, and pincode serviceability validation (`GET /v1/pincodes/{pincode}`).
- **Multilingual AI Conversation Agent:** Handles all 5 NDR reason codes (`CUSTOMER_NOT_REACHABLE`, `ADDRESS_ISSUE`, `FUTURE_DELIVERY_REQUESTED`, `CUSTOMER_REFUSED`, `COD_NOT_READY`) in English, Hindi, Hinglish, and Tamil; confirms before write-back; sends max 1 reminder on no-reply; closes politely on abuse/refusal.
- **Safety & Legal Guardrails:** PII masking (phone/address redacted before external LLM prompts/logs), hard block on refund/discount/free-delivery promises, immediate `STOP` opt-out, Sunday & >3-day date rejection.
- **Ops Console & Eval Hooks:** Live conversation list with filters, per-shipment event timeline, 1-click Human Takeover, rescue/cost metrics, automated `/api/eval/conversations` hooks, and 300-conversation eval harness.

### Out of Scope (Non-Scope for 5-Day Pilot)
- Direct Meta WhatsApp Business BSP approval / production WABA onboarding (simulated via WhatsApp-style web chat + eval hooks).
- Live payment gateway checkout hosting (uses TMS `payment-mode` prepaid switch).
- Courier rider mobile app changes or warehouse WMS integration.
- Automated outbound PSTN telephony carrier billing (voice fallback mocked/optional).

---

## 5. Key Risks & Mitigations

| Risk | Impact | Mitigation |
| :--- | :--- | :--- |
| **TMS drops responses or returns 5xx** | Double-booked courier runs & courier penalties | Mandatory deterministic `Idempotency-Key` per `(awb, action, payload_hash)` + read-before-retry verification via `GET /v1/shipments/{awb}`. |
| **PII leakage to third-party LLM** | Legal/compliance violation | Mask customer phone numbers & addresses (`[PHONE]`, `[ADDRESS]`) before any LLM call; log only masked transcripts. |
| **Hallucinated discounts/refunds** | Brand disputes & financial penalty | System prompt constraints + deterministic post-generation regex/policy filter blocking discount/refund promises. |
| **Invalid pincodes or Sunday slots** | Failed re-attempts & wasted courier capacity | Deterministic validation: enforce IST `today` to `+3 days`, block Sundays, and call `GET /v1/pincodes/{pincode}` before address write-back. |
| **Runaway LLM cost (> ₹10/rescue)** | Fails finance ROI gate | Deterministic fast-path for `STOP`/abuse/confirmations + compact prompts + cheap/fast model routing. |
