# Git Workflow, Security & Pre-Push Verification Policy

This repository is **public** (per assessment guidelines). Every line of code, config, and documentation must be verified before committing or pushing. **Never push blindly.**

---

## 1. Branching Strategy (No Direct Random Pushes to `main`)

- **`main` is protected:** `main` only receives verified, checkpoint-approved work.
- **Feature / Phase Branches:** All active development happens on scoped branches:
  - `feat/tms-client` (`tms-integrator`)
  - `feat/agent-safety` (`agent-builder`)
  - `feat/api-evals` (`api-eval-builder`)
  - `feat/ops-console` (`ops-ui-builder`)
  - `test/qa-audit` (`fresh-tester`)
- **Checkpoint Merge Gate:** A branch merges into `main` only after:
  1. `fresh-tester` runs the automated test suite and passes with zero regressions.
  2. `fde-lead` reviews the full diff and signs off on security, PII, and contract compliance.

---

## 2. Mandatory Pre-Push Line-by-Line Checklist

Before running `git commit` or `git push`, every developer/agent must run through this checklist:

1. **Inspect Every Changed Line:**
   - Run `git status` and `git diff` (and `git diff --staged` after staging).
   - Confirm no unintended files, debug `print()` statements, or edits outside your assigned folder.
2. **Zero Secrets & Zero PII:**
   - Verify `.env`, API keys (`GEMINI_API_KEY`, `OPENAI_API_KEY`, `tms_api_key`), bearer tokens, and raw customer phone numbers/addresses are **not** in any tracked file or test fixture.
   - Confirm `.gitignore` covers `.env`, `*.db`, `logs/`, `node_modules/`, and `__pycache__/`.
3. **Run Tests & Lints Before Push:**
   - `pytest` must pass 100% locally before pushing.
   - Eval hooks (`/api/eval/conversations`) must be verified against the exact schema.
4. **Atomic Conventional Commits:**
   - Use clear, scoped commit messages:
     - `docs(discovery): add M1 discovery note and architecture blueprint`
     - `feat(tms): add rate-limited idempotent TMS client`
     - `feat(agent): add multilingual state machine and PII masker`
     - `test(qa): add chaos 5xx, dropped-response, and STOP opt-out tests`

---

## 3. Senior OSS & Public Repo Hygiene

- **Provide `.env.example`:** Document every required environment variable with safe placeholder values (never real keys).
- **Pin Dependencies:** Keep `requirements.txt` and `package.json` clean and reproducible.
- **No Sensitive Logs in Git:** Never commit runtime SQLite `.db` files, trace dumps, or raw LLM request logs.
- **Clear `README.md`:** Include setup, environment flags (`ENABLE_EVAL_HOOKS`), architecture overview, and test commands so any reviewer can run the project in under 2 minutes.
