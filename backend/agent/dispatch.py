"""Last-Mile Dispatch Intelligence: P0/P1/P2 priority scoring and structured TMS tags."""

from __future__ import annotations

from typing import Any

from backend.contracts import ExtractedOutcome, GoldAction, NDREvent, Slot


def compute_dispatch_priority(ndr: NDREvent, outcome: ExtractedOutcome) -> dict[str, Any]:
    """Score a rescued shipment (P0/P1/P2) by Attempt #2 urgency, COD value, slot, and prepaid switch."""
    score = 0
    reasons: list[str] = []

    if ndr.attempt_number >= 2:
        score += 100
        reasons.append(f"Attempt#{ndr.attempt_number} (Last Chance)")

    if outcome.action == GoldAction.PREPAID:
        score += 15
        reasons.append("Prepaid Switched")
    elif ndr.cod_amount >= 2000:
        score += 30
        reasons.append(f"High COD ₹{int(ndr.cod_amount)}")
    elif ndr.cod_amount >= 1000:
        score += 15
        reasons.append(f"COD ₹{int(ndr.cod_amount)}")
    elif ndr.cod_amount >= 500:
        score += 5
        reasons.append(f"COD ₹{int(ndr.cod_amount)}")

    if outcome.slot == Slot.MORNING:
        score += 20
        reasons.append("Morning Slot")
    elif outcome.slot == Slot.AFTERNOON:
        score += 10
        reasons.append("Afternoon Slot")
    elif outcome.slot == Slot.EVENING:
        score += 5
        reasons.append("Evening Slot")

    if score >= 100 or ndr.attempt_number >= 2:
        tier = "P0"
    elif score >= 30:
        tier = "P1"
    else:
        tier = "P2"

    return {"score": score, "tier": tier, "reasons": reasons}


def format_dispatch_note(ndr: NDREvent, outcome: ExtractedOutcome) -> str:
    """Format a compact structured tag for Karan's TMS note field so riders see priority & landmark."""
    prio = compute_dispatch_priority(ndr, outcome)
    slot_label = outcome.slot.value.capitalize() if outcome.slot else "NextRun"
    landmark = (outcome.landmark or ndr.address.landmark or "").strip()
    parts = [prio["tier"], f"Attempt#{ndr.attempt_number}", slot_label]
    if landmark:
        parts.append(f"Near {landmark}")
    tag = " | ".join(parts)
    return f"[{tag}] Rescheduled via NDR Rescue Chat"
