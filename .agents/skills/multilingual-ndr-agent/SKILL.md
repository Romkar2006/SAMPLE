---
name: multilingual-ndr-agent
description: Deterministic state-machine + multilingual NLU conversation orchestration across EN, HI, Hinglish, and TA (M3 + Bonus).
---

# Skill: Multilingual NDR Conversation Agent

## Trigger
Use when building or tuning `backend/agent/` for customer conversations and eval hooks.

## Rules & Guardrails
1. **Rules Decide, LLM Talks:** Deterministic state machine controls transitions (`NEW -> CONTACTED -> COLLECTING -> AWAITING_CONFIRM -> WRITING -> RESOLVED/HANDOFF`).
2. **Reason-Aware Openers:** Tailor the first message to `reason_code` (`CUSTOMER_NOT_REACHABLE`, `ADDRESS_ISSUE`, `FUTURE_DELIVERY_REQUESTED`, `CUSTOMER_REFUSED`, `COD_NOT_READY`).
3. **4-Language Support:** Reply in the customer's language—English, Hinglish (Roman), Hindi (Devanagari script), or Tamil (Tamil script). Auto-detect from reply when `preferred_language` is `null`.
4. **Confirmation Before Write:** Always confirm extracted `reattempt`, `address_update`, `prepaid`, or `rto` details back to the customer before writing to TMS.
5. **No-Reply & Outage Fallback:** Send max 1 reminder on `no_reply` (plus optional voice fallback trigger) before handing to Ops. If LLM provider fails, send polite handoff message and escalate.
