---
name: eval-harness-grading
description: Run outcome-based 300-conversation evals, track INR cost per rescue, and verify /api/eval/* hooks (G1 + Test Hooks).
---

# Skill: Eval Harness & Unit-Economics Grading

## Trigger
Use when implementing or running `evals/` or verifying `/api/eval/conversations` hooks.

## Rules & Guardrails
1. **Exact Test Hooks:** Gate with `ENABLE_EVAL_HOOKS=true`:
   - `POST /api/eval/conversations` (`{"awb", "tms_api_key"}` -> `{"conversation_id", "messages": [{"text"}]}`)
   - `POST /api/eval/conversations/{id}/messages` (`{"text"}` -> `{"messages": [{"text"}]}`)
2. **Outcome Grading:** Grade final TMS/DB state and extracted fields (`action`, `day_offset`, `slot`, `line1`, `landmark`, `pincode`, `must_reject_pincode`)—not just chat text.
3. **Unit Economics:** Track token + API cost per conversation and verify **cost per rescued shipment < ₹10**.
4. **Multi-Trial Stability:** Support running multiple trials on non-deterministic LLM paths to measure pass-rate consistency.
