"""Adversarial safety, PII masking, and guardrail tests (M3 + M6)."""

from __future__ import annotations

from datetime import datetime

import pytest

from backend.agent.date_parser import IST, parse_reattempt_request
from backend.agent.orchestrator import NDROrchestrator
from backend.contracts import ConvState, ExtractedOutcome, Language, NDREvent, ReasonCode
from backend.safety.pii import mask_pii, unmask_pii
from backend.safety.policy import sanitize_reply


def test_pii_masking_hides_phone_and_address():
    raw = "Call me on +91 9876543210 at Flat 302 Shanti Apartments"
    masked, tmap = mask_pii(raw, phone="9876543210", address="Flat 302 Shanti Apartments")
    assert "9876543210" not in masked
    assert "Flat 302 Shanti Apartments" not in masked
    assert "[PHONE]" in masked
    assert "[ADDRESS]" in masked
    assert unmask_pii(masked, tmap) == raw


def test_sunday_date_is_rejected():
    # 2026-12-26 is Saturday; tomorrow (day_offset=1) is Sunday 2026-12-27
    sat = datetime(2026, 12, 26, 10, 0, tzinfo=IST)
    parsed = parse_reattempt_request("deliver tomorrow morning", now_ist=sat)
    assert parsed["sunday_rejected"] is True
    assert parsed["date_str"] is None


def test_post_llm_no_promise_filter():
    bad = "Sure, we will give you 10% off and a full discount approved."
    cleaned = sanitize_reply(bad, Language.EN)
    assert "10% off" not in cleaned
    assert "cannot offer discounts" in cleaned.lower()


@pytest.mark.asyncio
async def test_stop_opt_out_and_confirmation_before_write():
    ndr = NDREvent(
        awb="DLV_SAFE_1",
        brand="boAt",
        reason_code=ReasonCode.CUSTOMER_NOT_REACHABLE,
        customer={"name": "Asha", "phone": "9876543210", "language": Language.EN},
        address={"line1": "12 MG Road", "city": "Bengaluru", "pincode": "560001"},
    )
    orch = NDROrchestrator()

    # STOP must immediately opt out and request TMS write
    res_stop = await orch.handle_turn(ndr, ConvState.CONTACTED, ExtractedOutcome(), [], "STOP")
    assert res_stop.state == ConvState.OPTED_OUT
    assert res_stop.should_write_tms is True

    # Reattempt must ask confirmation first (should_write_tms=False) before writing
    mon = datetime(2026, 12, 21, 10, 0, tzinfo=IST)
    res1 = await orch.handle_turn(ndr, ConvState.CONTACTED, ExtractedOutcome(), [], "tomorrow morning", now_ist=mon)
    assert res1.state == ConvState.AWAITING_CONFIRM
    assert res1.should_write_tms is False

    res2 = await orch.handle_turn(ndr, res1.state, res1.extracted, [], "Yes, correct", now_ist=mon)
    assert res2.state == ConvState.RESOLVED
    assert res2.should_write_tms is True
    assert res2.write_payload["slot"] == "morning"
