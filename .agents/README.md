# Two-Layer Multi-Agent System (`.agents/`)

This directory defines the **Build-Time Multi-Agent Orchestrator (Layer B)** and its reusable **FDE Skills**.

## Layer A vs. Layer B
- **Layer A (Product Runtime):** *Rules decide. LLM talks. Workflow tracks state.* Deterministic Python state-machine code is the supervisor; no multi-agent overhead at runtime.
- **Layer B (Build-Time Team — 6 Agents):**
  1. `fde-lead` — Manager/Lead: owns `backend/contracts.py`, `docs/`, security/PII verification, and checkpoint merge gates.
  2. `tms-integrator` — Owns `backend/tms/` (M2 + M4: 30 pts).
  3. `agent-builder` — Owns `backend/agent/` & `backend/safety/` (M3 + M6 + Bonus: 30 + 30 pts).
  4. `api-eval-builder` — Owns `backend/api/`, `backend/db/`, `evals/` (Eval hooks, G1, G2).
  5. `ops-ui-builder` — Owns `frontend/` (M5: 15 pts).
  6. `fresh-tester` — Owns `tests/` (Engineering: 15 pts) — **isolated from builder context** for unbiased QA & security verification.
