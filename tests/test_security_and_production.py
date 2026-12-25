"""Security, adversarial, and production-readiness tests."""

from __future__ import annotations

import concurrent.futures
import sqlite3

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.agent.orchestrator import NDROrchestrator
from backend.contracts import BrandConfig, ConvState, ExtractedOutcome, GoldAction, Language, NDREvent, ReasonCode
from backend.db.database import init_db
from backend.db.repository import NDRRepository
from backend.main import create_app
from backend.safety.pii import mask_pii
from backend.safety.policy import sanitize_reply
from backend.tms.client import TMSClient, TMSClientError, validate_awb, validate_pincode


def test_awb_and_pincode_path_traversal_rejected():
    for bad_awb in ("../../admin", "AWB?x=1", "AWB/123", "a", ""):
        with pytest.raises(TMSClientError):
            validate_awb(bad_awb)

    for bad_pin in ("560001/../../admin", "56000", "56000a", ""):
        with pytest.raises(TMSClientError):
            validate_pincode(bad_pin)

    assert validate_awb("DLV_123-OK") == "DLV_123-OK"
    assert validate_pincode("560038") == "560038"


def test_api_rejects_malicious_awb_and_never_leaks_tms_api_key(monkeypatch, tmp_path):
    db_file = str(tmp_path / "sec.db")
    monkeypatch.setenv("ENABLE_EVAL_HOOKS", "true")

    async def fake_get_ndr(self, awb: str):
        return {
            "awb": awb,
            "brand": "Wakefit",
            "reason_code": "ADDRESS_ISSUE",
            "attempt_no": 1,
            "cod_amount": 499,
            "payment_mode": "COD",
            "customer": {"name": "Asha", "phone": "9876543210", "preferred_language": "en"},
            "address": {"line1": "12 MG Road", "city": "Bengaluru", "pincode": "560001"},
        }

    monkeypatch.setattr("backend.tms.client.TMSClient.get_ndr_by_awb", fake_get_ndr)

    app = create_app(db_path=db_file)
    client = TestClient(app)

    assert client.post("/api/eval/conversations", json={"awb": "../admin", "tms_api_key": "k"}).status_code == 400
    assert client.post("/api/chat/start", json={"awb": "AWB?foo=bar"}).status_code == 400

    res = client.post("/api/eval/conversations", json={"awb": "DLVSEC01", "tms_api_key": "SUPER_SECRET_KEY"})
    assert res.status_code == 200
    conv_id = res.json()["conversation_id"]

    list_resp = client.get("/api/ops/conversations")
    assert list_resp.status_code == 200
    assert "SUPER_SECRET_KEY" not in list_resp.text
    assert "tms_api_key_ref" not in list_resp.json()["items"][0]

    detail_resp = client.get(f"/api/ops/conversations/{conv_id}")
    assert detail_resp.status_code == 200
    assert "SUPER_SECRET_KEY" not in detail_resp.text
    assert "tms_api_key_ref" not in detail_resp.json()["conversation"]


def test_ops_auth_enforced_when_configured(monkeypatch, tmp_path):
    db_file = str(tmp_path / "auth.db")
    monkeypatch.setenv("OPS_API_KEY", "ops-secret-token")
    app = create_app(db_path=db_file)
    client = TestClient(app)

    assert client.get("/api/ops/conversations").status_code == 401
    assert client.get("/api/ops/metrics").status_code == 401
    assert client.put("/api/brands/Wakefit", json={"brand": "Wakefit"}).status_code == 401
    assert client.post("/api/ndr/sync").status_code == 401

    ok_headers = {"Authorization": "Bearer ops-secret-token"}
    assert client.get("/api/ops/conversations", headers=ok_headers).status_code == 200
    assert client.get("/api/ops/metrics", headers={"X-Ops-Key": "ops-secret-token"}).status_code == 200


def test_pii_masking_and_zero_promise_hardening():
    raw = "Reach me at 98765 43210 or 09123456789 or user@example.com at 12 mg road"
    masked, _ = mask_pii(raw, phone="9876543210", address="12 MG Road")
    assert "98765 43210" not in masked
    assert "09123456789" not in masked
    assert "user@example.com" not in masked
    assert "12 mg road" not in masked
    assert "[PHONE]" in masked
    assert "[EMAIL]" in masked
    assert "[ADDRESS]" in masked

    for bad_reply in (
        "I can offer you 15% off on your next order.",
        "Free shipping approved for your shipment!",
        "You will receive a refund for the delay.",
    ):
        cleaned = sanitize_reply(bad_reply, Language.EN)
        assert "cannot offer discounts" in cleaned.lower()


@pytest.mark.asyncio
async def test_terminal_states_and_brand_config_enforced():
    ndr = NDREvent(
        awb="DLV_TERM_1",
        brand="StrictBrand",
        reason_code=ReasonCode.COD_NOT_READY,
        customer={"name": "Kiran", "phone": "9876543210", "language": Language.EN},
        address={"line1": "101 Main Rd", "city": "Delhi", "pincode": "110001"},
    )
    orch = NDROrchestrator()

    for term_state in (ConvState.OPTED_OUT, ConvState.CLOSED_POLITELY, ConvState.HANDED_TO_OPS, ConvState.RESOLVED):
        res = await orch.handle_turn(ndr, term_state, ExtractedOutcome(), [], "Yes, confirm")
        assert res.state == term_state
        assert res.should_write_tms is False

    cfg = BrandConfig(brand="StrictBrand", allowed_actions=[GoldAction.REATTEMPT])
    res_prepaid = await orch.handle_turn(
        ndr, ConvState.CONTACTED, ExtractedOutcome(), [], "Switch to online prepaid", brand_config=cfg
    )
    assert res_prepaid.state == ConvState.COLLECTING
    assert res_prepaid.should_write_tms is False


@pytest.mark.asyncio
async def test_tms_http_date_retry_after_and_invalid_json():
    calls = {"n": 0}

    def handler(_req: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, headers={"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"}, json={"error": "rate"})
        return httpx.Response(200, json={"awb": "DLV1", "status": "open"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        client = TMSClient("https://tms.local", "k", http_client=http_client, base_backoff=0.01)
        data = await client.get_shipment("DLV1")
        assert data["awb"] == "DLV1"

    def html_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"<html>Gateway</html>")

    async with httpx.AsyncClient(transport=httpx.MockTransport(html_handler)) as http_client:
        client = TMSClient("https://tms.local", "k", http_client=http_client, base_backoff=0.01)
        with pytest.raises(TMSClientError):
            await client.get_shipment("DLV1")


def test_failed_tms_write_hands_to_ops_instead_of_resolving(monkeypatch, tmp_path):
    db_file = str(tmp_path / "fail_wb.db")
    monkeypatch.setenv("ENABLE_EVAL_HOOKS", "true")

    async def fake_get_ndr(self, awb: str):
        return {
            "awb": awb,
            "brand": "Wakefit",
            "reason_code": "COD_NOT_READY",
            "attempt_no": 1,
            "cod_amount": 500,
            "payment_mode": "COD",
            "customer": {"name": "Meera", "phone": "9811122233", "preferred_language": "en"},
            "address": {"line1": "22 Park St", "city": "Mumbai", "pincode": "400001"},
        }

    async def failing_write(self, awb: str, action, payload: dict):
        raise TMSClientError("TMS 503 outage", status_code=503)

    monkeypatch.setattr("backend.tms.client.TMSClient.get_ndr_by_awb", fake_get_ndr)
    monkeypatch.setattr("backend.tms.writeback.WriteBackService.execute_write", failing_write)

    app = create_app(db_path=db_file)
    client = TestClient(app)

    r1 = client.post("/api/eval/conversations", json={"awb": "DLVFAIL1", "tms_api_key": "k"})
    conv_id = r1.json()["conversation_id"]
    client.post(f"/api/eval/conversations/{conv_id}/messages", json={"text": "Pay online"})
    client.post(f"/api/eval/conversations/{conv_id}/messages", json={"text": "Yes"})

    detail = client.get(f"/api/ops/conversations/{conv_id}").json()
    assert detail["conversation"]["state"] == ConvState.HANDED_TO_OPS.value
    assert detail["conversation"]["handoff_reason"] == "tms_write_failed"


def test_repository_thread_safety(tmp_path):
    conn = sqlite3.connect(str(tmp_path / "threads.db"), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    init_db(conn)
    repo = NDRRepository(conn)

    def worker(i: int) -> None:
        ndr = NDREvent(
            awb=f"DLV_TH_{i}",
            brand="Wakefit",
            reason_code=ReasonCode.CUSTOMER_NOT_REACHABLE,
            customer={"name": f"U{i}", "phone": "9876543210"},
            address={"line1": "10 Main St", "city": "Delhi", "pincode": "110001"},
        )
        repo.upsert_ndr(ndr)
        cid = repo.create_conversation(ndr)
        repo.add_message(cid, "customer", "tomorrow morning")
        repo.add_shipment_event(ndr.awb, "TEST", "ok")

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(worker, range(24)))

    assert len(repo.list_conversations()) == 24
    conn.close()
