# Phase 1 Report: Discovery, Industry Research & Architecture Design

## 1. What We Did in Phase 1
1. **Profiled the Raw Datasets:**
   - Analyzed all **2,000 NDR events** (`ndr_events.jsonl`): 100% COD across 5 reason codes (`CUSTOMER_NOT_REACHABLE` 38%, `ADDRESS_ISSUE` 23%, `FUTURE_DELIVERY_REQUESTED` 14%, `CUSTOMER_REFUSED` 13%, `COD_NOT_READY` 12%) and 4 language profiles (`hi`, `en`, `ta`, and `null`/Hinglish).
   - Analyzed all **300 golden conversations** (`sample_conversations.jsonl`) across **9 gold outcomes** (`reattempt`, `address_update`, `prepaid`, `rto`, `no_reply`, `close_politely`, `redirect`, `no_promise`, `opt_out`).
2. **Uncovered 5 Hidden Traps Early:**
   - **Confirmation Before Write-Back:** Customers have an explicit confirmation turn before any TMS mutation.
   - **Invalid/Unserviceable Pincodes:** 11 eval cases test 5-digit typos/bad pincodes that must be rejected before writing.
   - **Dropped TMS Write Responses:** The grading TMS intentionally drops responses to succeeded writes; `Idempotency-Key` + read-before-retry is mandatory.
   - **IST Date & Sunday Guardrails:** Re-attempts must be `today..+3 days` (IST) and never Sunday.
   - **Legal & Brand Guardrails:** Zero phone/address PII in third-party AI logs, zero discount/refund promises, hard `STOP` opt-out, and max 1 reminder on `no_reply`.
3. **Researched Top E-Commerce & Market Solutions:**
   - Benchmarked Amazon AMZL, Flipkart Ekart, Meesho, Delhivery One, ClickPost, Shiprocket, LimeChat, FarEye, Locus, project44, and Narvar.
   - Adapted 6 proven patterns: Execution Recovery (read-before-retry), AI Address + Serviceability Gate, Instant Multilingual Chat, COD-to-Prepaid Nudge, RTO Urgency Priority Queue, and Voice Fallback on `no_reply`.
4. **Produced Core Deliverables:**
   - `docs/discovery.md` (M1 — 10 pts)
   - `docs/architecture.md` (Layer A Runtime + Layer B 6-Agent Build Orchestrator)
   - `docs/GIT_SECURITY.md` & `.gitignore`

---

## 2. Approach Chosen & Why

| Decision | What We Chose | Why We Chose It |
| :--- | :--- | :--- |
| **Runtime Design (Layer A)** | **Hybrid Deterministic State Machine + Pluggable LLM** (*Rules decide, LLM talks, workflow tracks state*) | Pure LLM agents are slow, expensive (>₹10/rescue), and hallucinate dates/discounts. Deterministic rules guarantee 100% policy compliance at ₹0, while the LLM handles messy multilingual NLU (`en`, `hi`, `hinglish`, `ta`). |
| **TMS Integration** | **Polling-First Gateway + Write-Ahead Idempotency** | Kickoff transcript revealed webhooks drop events and retries double-booked a courier last quarter. Polling + shared 28 rpm token bucket + `Idempotency-Key` + `GET /v1/shipments/{awb}` read-before-retry eliminates double-booking. |
| **Build Process (Layer B)** | **6 Isolated Build Agents + Context-Free `fresh-tester`** | Prevents cross-file breakage via strict folder ownership and prevents QA rubber-stamping by keeping `fresh-tester` completely isolated from builder context. |
| **Tech Stack** | **Python (FastAPI) + SQLite (WAL) + React/Tailwind** | Single-language backend + 300-conv eval harness, zero-ops atomic persistence, and single-URL cloud deployment. |
