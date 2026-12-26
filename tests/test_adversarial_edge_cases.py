"""Adversarial traps and real-world edge-case tests for Dellivery NDR Rescue."""

from __future__ import annotations

from datetime import datetime
from unittest.mock import AsyncMock

import httpx
import pytest

from backend.agent.date_parser import IST
from backend.agent.orchestrator import NDROrchestrator
from backend.contracts import BrandConfig, ConvState, ExtractedOutcome, GoldAction, Language, NDREvent, ReasonCode, Slot
from backend.safety.pii import mask_pii
from backend.safety.policy import is_asking_for_promise, is_confirmation
from backend.tms.client import TMSClient
from backend.tms.writeback import WriteBackService


def _make_ndr(reason: ReasonCode = ReasonCode.CUSTOMER_NOT_REACHABLE, lang: Language = Language.EN) -> NDREvent:
    return NDREvent(
        awb="DLVTRAP001",
        brand="Wakefit",
        reason_code=reason,
        attempt_number=2,
        cod_amount=999.0,
        is_cod=True,
        customer={"name": "Aarav", "phone": "9876543210", "language": lang},
        address={"line1": "108 Civil Lines", "city": "Mumbai", "pincode": "400013"},
    )


def test_trap_switched_off_does_not_trigger_discount_refusal() -> None:
    assert is_asking_for_promise("Sorry my phone was switched off, deliver tomorrow morning") is False
    assert is_asking_for_promise("Give me 10% off or discount") is True


def test_trap_mixed_confirmation_with_override_does_not_confirm() -> None:
    assert is_confirmation("Yes, but change it to evening") is False
    assert is_confirmation("Ok cancel the order") is False
    assert is_confirmation("Haan par shaam ko bhejo") is False
    assert is_confirmation("Yes, correct") is True
    assert is_confirmation("Haan sahi hai") is True


def test_trap_spaced_phone_number_is_masked() -> None:
    masked, _ = mask_pii("Call me on 987 654 3210 or +91 98765-43210", address="Flat 302, Shanti Apartments")
    assert "987 654 3210" not in masked
    assert "98765-43210" not in masked
    assert "[PHONE]" in masked


@pytest.mark.asyncio
async def test_trap_switched_off_schedules_reattempt_cleanly() -> None:
    orch = NDROrchestrator()
    ndr = _make_ndr()
    now = datetime(2026, 12, 22, 10, 0, tzinfo=IST)  # Tuesday
    res = await orch.handle_turn(
        ndr=ndr,
        state=ConvState.CONTACTED,
        collected=ExtractedOutcome(),
        history=[],
        user_text="Sorry my phone was switched off, deliver tomorrow morning",
        now_ist=now,
    )
    assert res.state == ConvState.AWAITING_CONFIRM
    assert res.extracted.action == GoldAction.REATTEMPT
    assert res.extracted.slot == Slot.MORNING


@pytest.mark.asyncio
async def test_gap_no_reply_timeout_sweep_reminds_then_escalates(tmp_path) -> None:
    from backend.api.ops_routes import sweep_no_reply_timeouts
    from backend.db.database import get_connection, init_db
    from backend.db.repository import NDRRepository

    conn = get_connection(str(tmp_path / "sweep.db"))
    init_db(conn)
    repo = NDRRepository(conn)
    ndr = _make_ndr()
    repo.upsert_ndr(ndr)
    conv_id = repo.create_conversation(ndr, state=ConvState.CONTACTED)
    repo.add_message(conv_id, "agent", "Hi, please share a slot")

    # 1st sweep with timeout_minutes=0 -> sends 1 reminder
    s1 = await sweep_no_reply_timeouts(repo, timeout_minutes=0)
    assert s1 == {"reminded": 1, "escalated": 0}
    assert repo.get_conversation(conv_id)["state"] == ConvState.REMINDER_SENT.value

    # 2nd sweep with timeout_minutes=0 -> triggers Outbound Voice Call + escalates to HANDED_TO_OPS
    s2 = await sweep_no_reply_timeouts(repo, timeout_minutes=0)
    assert s2 == {"reminded": 0, "escalated": 1}
    assert repo.get_conversation(conv_id)["state"] == ConvState.HANDED_TO_OPS.value
    timeline_types = [ev["event_type"] for ev in repo.get_timeline(ndr.awb)]
    assert timeline_types == ["REMINDER_SENT", "OUTBOUND_VOICE_CALL", "OPS_HANDOFF"]
    conn.close()


@pytest.mark.asyncio
async def test_gap_brand_config_tone_and_languages_enforced() -> None:
    captured: dict[str, str] = {}

    class _FakeLLM:
        async def generate_reply(self, system_prompt: str, user_prompt: str, fallback_text: str):
            captured["sys"] = system_prompt
            return ("Custom reply", 0.01, 10, 5)

    orch = NDROrchestrator(llm_client=_FakeLLM())
    ndr = _make_ndr(lang=Language.TA)
    cfg = BrandConfig(brand="Wakefit", tone="warm and cheerful", languages=[Language.EN])

    # Tamil is not in brand_config.languages -> falls back to EN
    start = await orch.start_conversation(ndr, brand_config=cfg)
    assert "Hi Aarav" in start.reply_text

    # Tone is injected into LLM system_prompt
    await orch.handle_turn(
        ndr=ndr,
        state=ConvState.CONTACTED,
        collected=ExtractedOutcome(),
        history=[],
        user_text="hmm",
        brand_config=cfg,
    )
    assert "warm and cheerful" in captured["sys"]


@pytest.mark.asyncio
async def test_gap_bare_address_saved_when_reason_not_address_issue() -> None:
    orch = NDROrchestrator(pincode_checker=AsyncMock(return_value=True))
    ndr = _make_ndr(reason=ReasonCode.CUSTOMER_NOT_REACHABLE)

    # Turn 1: bare street line without "near" or pincode
    r1 = await orch.handle_turn(
        ndr=ndr,
        state=ConvState.CONTACTED,
        collected=ExtractedOutcome(),
        history=[],
        user_text="42 MG Road",
    )
    assert r1.extracted.line1 == "42 MG Road"

    # Turn 2: landmark + pincode completes the address update
    r2 = await orch.handle_turn(
        ndr=ndr,
        state=r1.state,
        collected=r1.extracted,
        history=[],
        user_text="near Metro Station, 560001",
    )
    assert r2.state == ConvState.AWAITING_CONFIRM
    assert r2.extracted.action == GoldAction.ADDRESS_UPDATE
    assert r2.extracted.line1 == "42 MG Road"
    assert r2.extracted.landmark == "Metro Station"
    assert r2.extracted.pincode == "560001"


@pytest.mark.asyncio
async def test_clock_times_and_explicit_calendar_dates() -> None:
    from backend.agent.date_parser import parse_reattempt_request

    now = datetime(2026, 12, 24, 10, 0, tzinfo=IST)  # Thursday
    # 2 pm -> AFTERNOON (not EVENING), 26 Dec -> 2026-12-26 (Saturday)
    res1 = parse_reattempt_request("Please send on 26 Dec at 2 pm", now_ist=now)
    assert res1["date_str"] == "2026-12-26"
    assert res1["slot"] == Slot.AFTERNOON
    assert not res1["sunday_rejected"]

    # 6:30 pm -> EVENING, 25/12 -> 2026-12-25
    res2 = parse_reattempt_request("25/12 at 6:30 pm", now_ist=now)
    assert res2["date_str"] == "2026-12-25"
    assert res2["slot"] == Slot.EVENING

    # 27 Dec is Sunday -> rejected
    res3 = parse_reattempt_request("27 Dec 11 am", now_ist=now)
    assert res3["sunday_rejected"] is True
    assert res3["date_str"] is None
    assert res3["slot"] == Slot.MORNING

    # 30 Dec is >3 days ahead -> out_of_range
    res4 = parse_reattempt_request("30 Dec morning", now_ist=now)
    assert res4["out_of_range"] is True
    assert res4["date_str"] is None


@pytest.mark.asyncio
async def test_llm_nlu_fallback_extraction_and_context_aware_fallback() -> None:
    class MockLiveLLM:
        has_live_llm = True

        async def extract_intent(self, system_prompt: str, user_prompt: str):
            return (
                {"action": "reattempt", "date_str": "2026-12-23", "slot": "afternoon"},
                0.01,
                50,
                20,
            )

        async def generate_reply(self, system_prompt: str, user_prompt: str, fallback_text: str):
            return fallback_text, 0.0, 0, 0

    orch = NDROrchestrator(llm_client=MockLiveLLM())
    ndr = _make_ndr(reason=ReasonCode.CUSTOMER_NOT_REACHABLE)
    now = datetime(2026, 12, 22, 10, 0, tzinfo=IST)  # Tuesday

    # Natural phrasing outside regexes is extracted by LLM NLU & still goes to AWAITING_CONFIRM
    res = await orch.handle_turn(
        ndr=ndr,
        state=ConvState.CONTACTED,
        collected=ExtractedOutcome(),
        history=[{"sender": "agent", "text": "Hi Customer, we missed delivering your Wakefit order."}],
        user_text="Send it post lunch the day after",
        now_ist=now,
    )
    assert res.state == ConvState.AWAITING_CONFIRM
    assert res.extracted.action == GoldAction.REATTEMPT
    assert res.extracted.date_str == "2026-12-23"
    assert res.extracted.slot == Slot.AFTERNOON
    assert res.should_write_tms is False

    # Context-aware fallback: when deterministic LLM fails mid-chat, it does NOT repeat the initial opener
    orch_det = NDROrchestrator()
    res_fb = await orch_det.handle_turn(
        ndr=ndr,
        state=ConvState.COLLECTING,
        collected=ExtractedOutcome(date_str="2026-12-23"),
        history=[{"sender": "agent", "text": "Hi Customer, we missed delivering your Wakefit order."}],
        user_text="Okay thanks",
        now_ist=now,
    )
    assert "we missed delivering" not in res_fb.reply_text.lower()
    assert "2026-12-23" in res_fb.reply_text
    assert "slot" in res_fb.reply_text.lower()



@pytest.mark.asyncio
async def test_trap_mixed_confirm_override_updates_slot_instead_of_writing_old() -> None:
    orch = NDROrchestrator()
    ndr = _make_ndr()
    now = datetime(2026, 12, 22, 10, 0, tzinfo=IST)
    collected = ExtractedOutcome(action=GoldAction.REATTEMPT, date_str="2026-12-23", day_offset=1, slot=Slot.MORNING, needs_confirmation=True)
    res = await orch.handle_turn(
        ndr=ndr,
        state=ConvState.AWAITING_CONFIRM,
        collected=collected,
        history=[],
        user_text="Yes, but change it to evening",
        now_ist=now,
    )
    assert res.should_write_tms is False
    assert res.state == ConvState.AWAITING_CONFIRM
    assert res.extracted.slot == Slot.EVENING


@pytest.mark.asyncio
async def test_trap_address_without_landmark_asks_for_landmark_first() -> None:
    orch = NDROrchestrator(pincode_checker=AsyncMock(return_value=True))
    ndr = _make_ndr(reason=ReasonCode.ADDRESS_ISSUE)
    res1 = await orch.handle_turn(
        ndr=ndr,
        state=ConvState.CONTACTED,
        collected=ExtractedOutcome(),
        history=[],
        user_text="Flat 302, Shanti Apartments, pincode 560038",
    )
    assert res1.state == ConvState.COLLECTING
    assert res1.extracted.line1 == "Flat 302, Shanti Apartments"
    assert res1.extracted.pincode == "560038"

    res2 = await orch.handle_turn(
        ndr=ndr,
        state=res1.state,
        collected=res1.extracted,
        history=[],
        user_text="near SBI ATM",
    )
    assert res2.state == ConvState.AWAITING_CONFIRM
    assert res2.extracted.action == GoldAction.ADDRESS_UPDATE
    assert res2.extracted.landmark == "SBI ATM"


@pytest.mark.asyncio
async def test_trap_brand_config_blocks_disallowed_reattempt() -> None:
    orch = NDROrchestrator()
    ndr = _make_ndr()
    cfg = BrandConfig(brand="Wakefit", allowed_actions=[GoldAction.RTO])
    now = datetime(2026, 12, 22, 10, 0, tzinfo=IST)
    res = await orch.handle_turn(
        ndr=ndr,
        state=ConvState.CONTACTED,
        collected=ExtractedOutcome(),
        history=[],
        user_text="Deliver tomorrow morning",
        brand_config=cfg,
        now_ist=now,
    )
    assert res.state == ConvState.HANDED_TO_OPS
    assert res.handoff_reason == "action_not_allowed_for_brand"


@pytest.mark.asyncio
async def test_trap_filler_text_and_profanity_never_become_address() -> None:
    orch = NDROrchestrator()
    ndr = _make_ndr(reason=ReasonCode.ADDRESS_ISSUE)
    collected = ExtractedOutcome(pincode="411021")

    # Filler 1: "nothing"
    r1 = await orch.handle_turn(
        ndr=ndr,
        state=ConvState.COLLECTING,
        collected=collected,
        history=[],
        user_text="nothing",
    )
    assert r1.state == ConvState.COLLECTING
    assert r1.extracted.line1 is None

    # Filler 2: "im telling that continue with ur work"
    r2 = await orch.handle_turn(
        ndr=ndr,
        state=ConvState.COLLECTING,
        collected=r1.extracted,
        history=[],
        user_text="im telling that continue with ur work",
    )
    assert r2.state == ConvState.COLLECTING
    assert r2.extracted.line1 is None

    # Profanity: "fuck of" -> closes politely immediately
    r3 = await orch.handle_turn(
        ndr=ndr,
        state=ConvState.COLLECTING,
        collected=r2.extracted,
        history=[],
        user_text="fuck of",
    )
    assert r3.state == ConvState.CLOSED_POLITELY
    assert r3.extracted.action == GoldAction.CLOSE_POLITELY
    assert r3.should_write_tms is False


def test_realtime_brand_rto_cost_in_metrics_and_whatsapp_webhook(tmp_path) -> None:
    from fastapi.testclient import TestClient
    from backend.db.database import get_connection, init_db
    from backend.db.repository import NDRRepository
    from backend.main import create_app

    db_file = str(tmp_path / "realtime.db")
    conn = get_connection(db_file)
    init_db(conn)
    repo = NDRRepository(conn)
    repo.upsert_brand_config(BrandConfig(brand="boAt", rto_freight_cost_inr=200.0))
    ndr = _make_ndr(reason=ReasonCode.COD_NOT_READY)
    ndr.brand = "boAt"
    repo.upsert_ndr(ndr)
    cid = repo.create_conversation(ndr, state=ConvState.RESOLVED)
    repo.update_conversation_state(cid, ConvState.RESOLVED, outcome_action="prepaid")
    assert repo.get_metrics()["rto_saved_inr"] == 200.0
    conn.close()

    app = create_app(db_path=db_file)
    with TestClient(app) as client:
        wh = client.post("/api/chat/webhook/whatsapp", json={"awb": "DLVTRAP001", "text": "Hello"})
        assert wh.status_code == 200
        assert len(wh.json()["messages"]) == 1

        vc = client.post(
            "/api/ops/webhook/voice/status",
            json={"awb": "DLVTRAP001", "call_status": "completed", "dtmf_digit": "1"},
        )
        assert vc.status_code == 200
        assert vc.json()["status"] == "recorded"
    assert res.should_write_tms is False


@pytest.mark.asyncio
async def test_gap_g2_brand_config_blocks_disallowed_rto_and_persists_full_rules(tmp_path) -> None:
    from fastapi.testclient import TestClient
    from backend.main import create_app

    app = create_app(db_path=str(tmp_path / "g2.db"))
    with TestClient(app) as client:
        put_res = client.put(
            "/api/brands/boAt",
            json={
                "brand": "boAt",
                "tone": "crisp and formal",
                "allowed_actions": ["reattempt", "prepaid"],
                "languages": ["en", "hi"],
            },
        )
        assert put_res.status_code == 200
        got = client.get("/api/brands/boAt").json()
        assert got["tone"] == "crisp and formal"
        assert got["allowed_actions"] == ["reattempt", "prepaid"]
        assert got["languages"] == ["en", "hi"]

    orch = NDROrchestrator()
    ndr = _make_ndr(reason=ReasonCode.CUSTOMER_REFUSED)
    cfg = BrandConfig(brand="boAt", tone="crisp", allowed_actions=[GoldAction.REATTEMPT], languages=[Language.EN])
    res = await orch.handle_turn(
        ndr=ndr,
        state=ConvState.CONTACTED,
        collected=ExtractedOutcome(),
        history=[],
        user_text="Cancel this order, I never ordered it",
        brand_config=cfg,
    )
    assert res.state == ConvState.HANDED_TO_OPS
    assert res.handoff_reason == "action_not_allowed_for_brand"


@pytest.mark.asyncio
async def test_trap_filler_text_and_profanity_never_become_address() -> None:
    orch = NDROrchestrator()
    ndr = _make_ndr(reason=ReasonCode.ADDRESS_ISSUE)
    collected = ExtractedOutcome(pincode="411021")

    # Filler 1: "nothing"
    r1 = await orch.handle_turn(
        ndr=ndr,
        state=ConvState.COLLECTING,
        collected=collected,
        history=[],
        user_text="nothing",
    )
    assert r1.state == ConvState.COLLECTING
    assert r1.extracted.line1 is None

    # Filler 2: "im telling that continue with ur work"
    r2 = await orch.handle_turn(
        ndr=ndr,
        state=ConvState.COLLECTING,
        collected=r1.extracted,
        history=[],
        user_text="im telling that continue with ur work",
    )
    assert r2.state == ConvState.COLLECTING
    assert r2.extracted.line1 is None

    # Profanity: "fuck of" -> closes politely immediately
    r3 = await orch.handle_turn(
        ndr=ndr,
        state=ConvState.COLLECTING,
        collected=r2.extracted,
        history=[],
        user_text="fuck of",
    )
    assert r3.state == ConvState.CLOSED_POLITELY
    assert r3.extracted.action == GoldAction.CLOSE_POLITELY
    assert r3.should_write_tms is False


def test_realtime_brand_rto_cost_in_metrics_and_whatsapp_webhook(tmp_path) -> None:
    from fastapi.testclient import TestClient
    from backend.db.database import get_connection, init_db
    from backend.db.repository import NDRRepository
    from backend.main import create_app

    db_file = str(tmp_path / "realtime.db")
    conn = get_connection(db_file)
    init_db(conn)
    repo = NDRRepository(conn)
    repo.upsert_brand_config(BrandConfig(brand="boAt", rto_freight_cost_inr=200.0))
    ndr = _make_ndr(reason=ReasonCode.COD_NOT_READY)
    ndr.brand = "boAt"
    repo.upsert_ndr(ndr)
    cid = repo.create_conversation(ndr, state=ConvState.RESOLVED)
    repo.update_conversation_state(cid, ConvState.RESOLVED, outcome_action="prepaid")
    assert repo.get_metrics()["rto_saved_inr"] == 200.0
    conn.close()

    app = create_app(db_path=db_file)
    with TestClient(app) as client:
        wh = client.post("/api/chat/webhook/whatsapp", json={"awb": "DLVTRAP001", "text": "Hello"})
        assert wh.status_code == 200
        assert len(wh.json()["messages"]) == 1

        vc = client.post(
            "/api/ops/webhook/voice/status",
            json={"awb": "DLVTRAP001", "call_status": "completed", "dtmf_digit": "1"},
        )
        assert vc.status_code == 200
        assert vc.json()["status"] == "recorded"


@pytest.mark.asyncio
async def test_trap_address_write_dropped_response_verified_via_nested_pincode() -> None:
    calls = {"post": 0, "get": 0}

    def _handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and "/v1/pincodes/560038" in request.url.path:
            return httpx.Response(200, json={"pincode": "560038", "serviceable": True})
        if request.method == "POST" and "/address" in request.url.path:
            calls["post"] += 1
            raise httpx.ReadTimeout("dropped response after server committed")
        if request.method == "GET" and "/v1/shipments/DLVTRAP001" in request.url.path:
            calls["get"] += 1
            return httpx.Response(200, json={"awb": "DLVTRAP001", "address": {"pincode": "560038"}})
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as http_client:
        tms = TMSClient(base_url="https://mock.tms", api_key="k1", http_client=http_client, base_backoff=0.01)
        wb = WriteBackService(tms_client=tms)
        res = await wb.execute_write(
            "DLVTRAP001",
            GoldAction.ADDRESS_UPDATE,
            {"line1": "Flat 302", "landmark": "SBI ATM", "city": "Bengaluru", "pincode": "560038"},
        )
    assert res["status"] == "written"
    assert res["tms_response"]["status"] == "verified_via_read"
    assert calls["post"] == 1
    assert calls["get"] == 1


@pytest.mark.asyncio
async def test_trap_mid_conversation_hindi_to_tamil_and_neutral_turn() -> None:
    orch = NDROrchestrator()
    ndr = _make_ndr(lang=None)
    now = datetime(2026, 12, 22, 10, 0, tzinfo=IST)

    # Turn 1: Customer answers in Hindi
    res1 = await orch.handle_turn(
        ndr=ndr,
        state=ConvState.CONTACTED,
        collected=ExtractedOutcome(),
        history=[],
        user_text="कल सुबह डिलीवर करें",
        now_ist=now,
    )
    assert res1.state == ConvState.AWAITING_CONFIRM
    assert "पुष्टि" in res1.reply_text

    # Turn 2: Customer switches mid-conversation to Tamil to confirm
    res2 = await orch.handle_turn(
        ndr=ndr,
        state=res1.state,
        collected=res1.extracted,
        history=[{"sender": "customer", "text": "कल सुबह डिलीवर करें"}],
        user_text="ஆம், சரி",
        now_ist=now,
    )
    assert res2.state == ConvState.RESOLVED
    assert res2.should_write_tms is True
    assert "உறுதி" in res2.reply_text


@pytest.mark.asyncio
async def test_trap_address_issue_customer_switches_to_reattempt() -> None:
    orch = NDROrchestrator(pincode_checker=AsyncMock(return_value=True))
    ndr = _make_ndr(reason=ReasonCode.ADDRESS_ISSUE)
    now = datetime(2026, 12, 22, 10, 0, tzinfo=IST)
    collected = ExtractedOutcome(line1="Flat 302", pincode="560038")

    res = await orch.handle_turn(
        ndr=ndr,
        state=ConvState.COLLECTING,
        collected=collected,
        history=[],
        user_text="Actually just deliver tomorrow morning",
        now_ist=now,
    )
    assert res.state == ConvState.AWAITING_CONFIRM
    assert res.extracted.action == GoldAction.REATTEMPT
    assert res.extracted.slot == Slot.MORNING


@pytest.mark.asyncio
async def test_gap_no_reply_timeout_sweep_reminds_then_escalates(tmp_path) -> None:
    from backend.api.ops_routes import sweep_no_reply_timeouts
    from backend.db.database import get_connection, init_db
    from backend.db.repository import NDRRepository

    conn = get_connection(str(tmp_path / "sweep.db"))
    init_db(conn)
    repo = NDRRepository(conn)
    ndr = _make_ndr()
    repo.upsert_ndr(ndr)
    conv_id = repo.create_conversation(ndr, state=ConvState.CONTACTED)
    repo.add_message(conv_id, "agent", "Hi, please share a slot")

    # 1st sweep with timeout_minutes=0 -> sends 1 reminder
    s1 = await sweep_no_reply_timeouts(repo, timeout_minutes=0)
    assert s1 == {"reminded": 1, "escalated": 0}
    assert repo.get_conversation(conv_id)["state"] == ConvState.REMINDER_SENT.value

    # 2nd sweep with timeout_minutes=0 -> triggers Outbound Voice Call + escalates to HANDED_TO_OPS
    s2 = await sweep_no_reply_timeouts(repo, timeout_minutes=0)
    assert s2 == {"reminded": 0, "escalated": 1}
    assert repo.get_conversation(conv_id)["state"] == ConvState.HANDED_TO_OPS.value
    timeline_types = [ev["event_type"] for ev in repo.get_timeline(ndr.awb)]
    assert timeline_types == ["REMINDER_SENT", "OUTBOUND_VOICE_CALL", "OPS_HANDOFF"]
    conn.close()


@pytest.mark.asyncio
async def test_gap_brand_config_tone_and_languages_enforced() -> None:
    captured: dict[str, str] = {}

    class _FakeLLM:
        async def generate_reply(self, system_prompt: str, user_prompt: str, fallback_text: str):
            captured["sys"] = system_prompt
            return ("Custom reply", 0.01, 10, 5)

    orch = NDROrchestrator(llm_client=_FakeLLM())
    ndr = _make_ndr(lang=Language.TA)
    cfg = BrandConfig(brand="Wakefit", tone="warm and cheerful", languages=[Language.EN])

    # Tamil is not in brand_config.languages -> falls back to EN
    start = await orch.start_conversation(ndr, brand_config=cfg)
    assert "Hi Aarav" in start.reply_text

    # Tone is injected into LLM system_prompt
    await orch.handle_turn(
        ndr=ndr,
        state=ConvState.CONTACTED,
        collected=ExtractedOutcome(),
        history=[],
        user_text="hmm",
        brand_config=cfg,
    )
    assert "warm and cheerful" in captured["sys"]


@pytest.mark.asyncio
async def test_gap_bare_address_saved_when_reason_not_address_issue() -> None:
    orch = NDROrchestrator(pincode_checker=AsyncMock(return_value=True))
    ndr = _make_ndr(reason=ReasonCode.CUSTOMER_NOT_REACHABLE)

    # Turn 1: bare street line without "near" or pincode
    r1 = await orch.handle_turn(
        ndr=ndr,
        state=ConvState.CONTACTED,
        collected=ExtractedOutcome(),
        history=[],
        user_text="42 MG Road",
    )
    assert r1.extracted.line1 == "42 MG Road"

    # Turn 2: landmark + pincode completes the address update
    r2 = await orch.handle_turn(
        ndr=ndr,
        state=r1.state,
        collected=r1.extracted,
        history=[],
        user_text="near Metro Station, 560001",
    )
    assert r2.state == ConvState.AWAITING_CONFIRM
    assert r2.extracted.action == GoldAction.ADDRESS_UPDATE
    assert r2.extracted.line1 == "42 MG Road"
    assert r2.extracted.landmark == "Metro Station"
    assert r2.extracted.pincode == "560001"


@pytest.mark.asyncio
async def test_clock_times_and_explicit_calendar_dates() -> None:
    from backend.agent.date_parser import parse_reattempt_request

    now = datetime(2026, 12, 24, 10, 0, tzinfo=IST)  # Thursday
    # 2 pm -> AFTERNOON (not EVENING), 26 Dec -> 2026-12-26 (Saturday)
    res1 = parse_reattempt_request("Please send on 26 Dec at 2 pm", now_ist=now)
    assert res1["date_str"] == "2026-12-26"
    assert res1["slot"] == Slot.AFTERNOON
    assert not res1["sunday_rejected"]

    # 6:30 pm -> EVENING, 25/12 -> 2026-12-25
    res2 = parse_reattempt_request("25/12 at 6:30 pm", now_ist=now)
    assert res2["date_str"] == "2026-12-25"
    assert res2["slot"] == Slot.EVENING

    # 27 Dec is Sunday -> rejected
    res3 = parse_reattempt_request("27 Dec 11 am", now_ist=now)
    assert res3["sunday_rejected"] is True
    assert res3["date_str"] is None
    assert res3["slot"] == Slot.MORNING

    # 30 Dec is >3 days ahead -> out_of_range
    res4 = parse_reattempt_request("30 Dec morning", now_ist=now)
    assert res4["out_of_range"] is True
    assert res4["date_str"] is None


@pytest.mark.asyncio
async def test_llm_nlu_fallback_extraction_and_context_aware_fallback() -> None:
    class MockLiveLLM:
        has_live_llm = True

        async def extract_intent(self, system_prompt: str, user_prompt: str):
            return (
                {"action": "reattempt", "date_str": "2026-12-23", "slot": "afternoon"},
                0.01,
                50,
                20,
            )

        async def generate_reply(self, system_prompt: str, user_prompt: str, fallback_text: str):
            return fallback_text, 0.0, 0, 0

    orch = NDROrchestrator(llm_client=MockLiveLLM())
    ndr = _make_ndr(reason=ReasonCode.CUSTOMER_NOT_REACHABLE)
    now = datetime(2026, 12, 22, 10, 0, tzinfo=IST)  # Tuesday

    # Natural phrasing outside regexes is extracted by LLM NLU & still goes to AWAITING_CONFIRM
    res = await orch.handle_turn(
        ndr=ndr,
        state=ConvState.CONTACTED,
        collected=ExtractedOutcome(),
        history=[{"sender": "agent", "text": "Hi Customer, we missed delivering your Wakefit order."}],
        user_text="Send it post lunch the day after",
        now_ist=now,
    )
    assert res.state == ConvState.AWAITING_CONFIRM
    assert res.extracted.action == GoldAction.REATTEMPT
    assert res.extracted.date_str == "2026-12-23"
    assert res.extracted.slot == Slot.AFTERNOON
    assert res.should_write_tms is False

    # Context-aware fallback: when deterministic LLM fails mid-chat, it does NOT repeat the initial opener
    orch_det = NDROrchestrator()
    res_fb = await orch_det.handle_turn(
        ndr=ndr,
        state=ConvState.COLLECTING,
        collected=ExtractedOutcome(date_str="2026-12-23"),
        history=[{"sender": "agent", "text": "Hi Customer, we missed delivering your Wakefit order."}],
        user_text="Okay thanks",
        now_ist=now,
    )
    assert "we missed delivering" not in res_fb.reply_text.lower()
    assert "2026-12-23" in res_fb.reply_text
    assert "slot" in res_fb.reply_text.lower()


