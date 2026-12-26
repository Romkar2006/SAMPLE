# Build Agents Directory (`AGENTS/`)

This folder contains the complete, self-contained specifications for the **6 Build Agents (Layer B)** that construct, verify, and harden the **Dellivery NDR Rescue** system.

## Two-Layer Separation
- **Layer A (Product Runtime):** *Rules decide. LLM talks. Workflow tracks state.* Deterministic Python code is the runtime supervisor; no multi-agent overhead in production.
- **Layer B (Build-Time Agents — 6 Specialists + Lead):**

| # | Agent File | Role | Owned Folder(s) | Points |
| :-: | :--- | :--- | :--- | :---: |
| 1 | `01_fde_lead.md` | Lead / Manager & Security Gate | `docs/`, `backend/contracts.py`, root config | 10 (M1) |
| 2 | `02_tms_integrator.md` | TMS Gateway & Write-Back | `backend/tms/` | 30 (M2 + M4) |
| 3 | `03_agent_builder.md` | Multilingual Agent & Safety | `backend/agent/`, `backend/safety/` | 30 (M3 + M6) + 30 Bonus |
| 4 | `04_api_eval_builder.md` | FastAPI, SQLite, Hooks & Evals | `backend/api/`, `backend/db/`, `evals/` | G1 + G2 + Hooks |
| 5 | `05_ops_ui_builder.md` | Ops Console & Chat Simulator | `frontend/` | 15 (M5) |
| 6 | `06_fresh_tester.md` | Isolated Fresh QA & Security | `tests/` | 15 (Engineering) |

## Execution Order
1. **Checkpoint 0 (`fde-lead`):** Lock `backend/contracts.py`, SQLite schema, `.env.example`, and isolated git branch.
2. **Checkpoint 1 (Parallel):** `tms-integrator` + `agent-builder` + `api-eval-builder` build against locked contracts.
3. **Checkpoint 2:** `ops-ui-builder` wires the Ops Console & WhatsApp-style simulator to backend APIs.
4. **Checkpoint 3 (`fresh-tester` → `fde-lead`):** Context-free QA & security audit, 300-conversation eval benchmark, and pre-push `docs/GIT_SECURITY.md` gate before merging to `main`.
