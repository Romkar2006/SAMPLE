"""Tests for Last-Mile Dispatch Intelligence: P0/P1/P2 scoring, slot load balancing, and Run-Sheet API."""

from __future__ import annotations

from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from backend.agent.date_parser import IST
from backend.agent.dispatch import compute_dispatch_priority, format_dispatch_note
from backend.agent.orchestrator import NDROrchestrator
from backend.contracts import ConvState, ExtractedOutcome, GoldAction, NDREvent, ReasonCode, Slot
from backend.db.database import get_connection, init_db
from backend.db.repository import NDRRepository
from backend.main import create_app


def _ndr(awb: str, attempt: int = 1, cod: float = 499.0, pincode: str = "560038", landmark: str = "SBI ATM") -> NDREvent:
    return NDREvent(
        awb=awb,
        brand="Wakefit",
        reason_code=ReasonCode.CUSTOMER_NOT_REACHABLE,
        attempt_number=attempt,
        cod_amount=cod,
        is_cod=True,
        customer={"name": "Aarav", "phone": "9876543210"},
        address={"line1": "Flat 302", "landmark": landmark, "city": "Bengaluru", "pincode": pincode},
    )


def test_dispatch_priority_scoring_and_tms_tag() -> None:
    ndr_p0 = _ndr("DLV_P0", attempt=2, cod=2400.0, landmark="SBI ATM")
    out_p0 = ExtractedOutcome(action=GoldAction.REATTEMPT, date_str="2026-12-23", slot=Slot.MORNING, landmark="SBI ATM")
    prio0 = compute_dispatch_priority(ndr_p0, out_p0)
    assert prio0["tier"] == "P0"
    assert prio0["score"] >= 150
    tag = format_dispatch_note(ndr_p0, out_p0)
    assert tag.startswith("[P0 | Attempt#2 | Morning | Near SBI ATM]")

    ndr_p1 = _ndr("DLV_P1", attempt=1, cod=2500.0)
    out_p1 = ExtractedOutcome(action=GoldAction.REATTEMPT, date_str="2026-12-23", slot=Slot.MORNING)
    assert compute_dispatch_priority(ndr_p1, out_p1)["tier"] == "P1"

    ndr_p2 = _ndr("DLV_P2", attempt=1, cod=299.0)
    out_p2 = ExtractedOutcome(action=GoldAction.REATTEMPT, date_str="2026-12-23", slot=Slot.EVENING)
    assert compute_dispatch_priority(ndr_p2, out_p2)["tier"] == "P2"


@pytest.mark.asyncio
async def test_slot_load_balancer_suggests_afternoon_when_morning_full() -> None:
    orch = NDROrchestrator(slot_load_checker=lambda pin, d, s: 30 if s == "morning" else 2, max_slot_capacity=30)
    ndr = _ndr("DLV_LOAD1")
    now = datetime(2026, 12, 22, 10, 0, tzinfo=IST)
    res = await orch.handle_turn(
        ndr=ndr,
        state=ConvState.CONTACTED,
        collected=ExtractedOutcome(),
        history=[],
        user_text="Deliver tomorrow morning",
        now_ist=now,
    )
    assert res.state == ConvState.COLLECTING
    assert "afternoon" in res.reply_text.lower()
    assert "30 stops" in res.reply_text


def test_ops_dispatch_plan_clusters_by_pincode_slot_and_priority(tmp_path) -> None:
    db_file = str(tmp_path / "dispatch.db")
    conn = get_connection(db_file)
    init_db(conn)
    repo = NDRRepository(conn)

    # Seed 3 resolved shipments: P2 evening, P0 morning, P1 morning
    for awb, attempt, cod, slot in [
        ("DLV_LOW", 1, 299.0, Slot.EVENING),
        ("DLV_CRIT", 2, 1800.0, Slot.MORNING),
        ("DLV_MED", 1, 2200.0, Slot.MORNING),
    ]:
        ndr = _ndr(awb, attempt=attempt, cod=cod, pincode="560038")
        repo.upsert_ndr(ndr)
        cid = repo.create_conversation(ndr, state=ConvState.RESOLVED)
        out = ExtractedOutcome(action=GoldAction.REATTEMPT, date_str="2026-12-23", slot=slot, landmark="SBI ATM")
        repo.update_conversation_state(cid, ConvState.RESOLVED, collected=out, outcome_action="reattempt")
    conn.close()

    app = create_app(db_path=db_file)
    with TestClient(app) as client:
        r = client.get("/api/ops/dispatch-plan", params={"pincode": "560038"})
        assert r.status_code == 200
        data = r.json()
        assert data["summary"]["p0_count"] == 1
        assert data["summary"]["p1_count"] == 1
        assert data["summary"]["p2_count"] == 1
        awbs = [it["awb"] for it in data["items"]]
        # Morning P0 -> Morning P1 -> Evening P2
        assert awbs == ["DLV_CRIT", "DLV_MED", "DLV_LOW"]
