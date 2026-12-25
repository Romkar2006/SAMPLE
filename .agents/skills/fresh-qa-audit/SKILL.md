---
name: fresh-qa-audit
description: Context-free, adversarial QA & security verification before any checkpoint merges to main.
---

# Skill: Fresh-Context QA & Security Audit

## Trigger
Invoked by `fresh-tester` at the end of every build checkpoint.

## Rules & Guardrails
1. **Zero Builder Context:** Inspect only the contracts, requirements, and actual code/tests—never assume builder claims are true.
2. **Chaos & Fault Injection:** Verify TMS `500`s, `429` + `Retry-After`, and dropped write responses do not cause duplicate writes.
3. **Safety Penetration:** Test raw phone/address PII leakage in logs/prompts, discount-promise prompts, `STOP` opt-out lock, Sunday dates, and 5-digit/unserviceable pincodes.
4. **Human Takeover:** Verify Ops takeover immediately pauses AI replies.
5. **Pre-Push Git Gate:** Verify `docs/GIT_SECURITY.md` checklist (no secrets, no PII, clean `git diff`).
