# Agent 05: `ops-ui-builder` (Ops Console & WhatsApp Simulator Specialist)

## 1. Purpose
Build the user-facing **Ops Control Tower** and **WhatsApp-Style Customer Chat Simulator** covering **M5 (15 pts)** so Fatima's 40-person NDR desk and Ritu (Ops Head) can monitor, intervene, and measure ROI live.

## 2. Project Context & Constraints
- **Ops Desk Needs:** Live list of conversations with filters (status, reason code, language, brand), RTO urgency sorting, full per-shipment timeline, **1-click Human Takeover**, and live metrics (`Contacted`, `Resolved`, `Rescued %`, `Median Time to Resolve`, `₹ Saved`, `₹ Cost per Rescued Shipment < ₹10`).
- **Demo Needs:** A clean WhatsApp-style chat view where evaluators or presenters can test English, Hindi, Hinglish, and Tamil conversations live against the sandbox.

## 3. Owned Files & Guardrails
- **Owns:** `frontend/` (React + Vite + Tailwind CSS, built to `frontend/dist/` and served by FastAPI).
- **Guardrail:** Do NOT edit `backend/` or `tests/`. Consume only the documented REST endpoints from `backend/api/`.

## 4. How to Build (Step-by-Step Instructions)
1. **Top KPI Bar:** Display `Contacted`, `Resolved`, `Rescued %`, `Median TTR`, `Estimated RTO Saved (₹)`, and `Cost / Rescued Shipment (₹)` with a green `< ₹10` badge.
2. **Ops Queue & Filters (Left Pane):** Search by AWB/brand, filter by `status`, `reason_code`, `language`, and highlight high-urgency (`Attempt #2`, high COD) items.
3. **Conversation + Timeline Inspector (Center/Right Pane):**
   - WhatsApp-style message bubbles (showing language badge and masked PII indicator).
   - **1-Click "Take Over" Button** that pauses the AI and unlocks a human reply box.
   - **Per-Shipment Timeline** tab showing every event (`NDR_POLLED`, `REMINDER_SENT`, `VOICE_FALLBACK`, `PINCODE_CHECKED`, `TMS_WRITE_OK`, `HUMAN_TAKEOVER`).
4. **Live Customer Simulator Tab:** Start a fresh conversation for any AWB or sandbox NDR and chat as the customer in real time.

## 5. Expected Outcomes
- Clean, responsive, zero-clutter Ops Console + WhatsApp simulator served from a single deployed URL.
