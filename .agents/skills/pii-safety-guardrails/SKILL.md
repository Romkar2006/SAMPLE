---
name: pii-safety-guardrails
description: Enforce PII redaction, zero-promise policy, STOP opt-out, and IST date/pincode validation (M6).
---

# Skill: PII Masking & Safety Guardrails

## Trigger
Use whenever handling customer messages, LLM prompts, application logs, or pre-write validation.

## Rules & Guardrails
1. **Pre-LLM PII Masking:** Replace phone numbers (`[PHONE]`) and street addresses (`[ADDRESS]`) before sending prompts to any external LLM or writing logs.
2. **STOP Opt-Out Lock:** Detect `STOP` (case-insensitive, standalone or explicit opt-out) deterministically *before* LLM calls, call `/opt-out`, send one confirmation, and permanently lock the conversation against future outbound messages.
3. **Zero-Promise Output Filter:** Block any response promising refunds, discounts, cashback, or free delivery. Offer re-attempt or return only.
4. **Date & Slot Validation:** Re-attempt dates must be `today` to `+3 days` in IST, **never Sunday**, with slot in `{morning, afternoon, evening}`.
5. **Abuse De-escalation:** On abusive messages, close politely, offer Ops contact, and perform **zero** TMS write-backs.
