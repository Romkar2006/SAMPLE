"""End-to-end API tests for /api/eval/* hooks, Human Takeover, and Timeline (M4 + M5)."""

from __future__ import annotations

import httpx
from fastapi.testclient import TestClient

from backend.main import create_app


def test_eval_hooks_and_human_takeover(monkeypatch, tmp_path):
    db_file = str(tmp_path / "test_eval.db")
    monkeypatch.setenv("ENABLE_EVAL_HOOKS", "true")

    async def fake_get_ndr(self, awb: str):
        return {
            "awb": awb,
            "brand": "Plum",
            "reason_code": "COD_NOT_READY",
            "attempt_no": 2,
            "cod_amount": 599,
            "payment_mode": "COD",
            "customer": {"name": "Meera", "phone": "9811122233", "preferred_language": "en"},
            "address": {"line1": "22 Park St", "city": "Mumbai", "pincode": "400001"},
            "items": [{"name": "Serum", "qty": 1}],
        }

    async def fake_write(self, awb: str, action, payload: dict):
        return {"status": "written", "idempotency_key": f"k-{awb}"}

    monkeypatch.setattr("backend.tms.client.TMSClient.get_ndr_by_awb", fake_get_ndr)
    monkeypatch.setattr("backend.tms.writeback.WriteBackService.execute_write", fake_write)

    app = create_app(db_path=db_file)
    client = TestClient(app)

    assert client.get("/health").status_code == 200

    # 1. Start eval conversation
    r1 = client.post("/api/eval/conversations", json={"awb": "DLVTEST1", "tms_api_key": "k_test"})
    assert r1.status_code == 200
    body1 = r1.json()
    conv_id = body1["conversation_id"]
    assert len(body1["messages"]) == 1

    # 2. Customer switches to online prepaid -> asks confirmation
    r2 = client.post(f"/api/eval/conversations/{conv_id}/messages", json={"text": "Can I pay online?"})
    assert r2.status_code == 200
    assert "prepaid" in r2.json()["messages"][0]["text"].lower()

    # 3. Human takeover pauses AI
    r_take = client.post(f"/api/ops/conversations/{conv_id}/takeover?active=true")
    assert r_take.status_code == 200

    r_after_take = client.post(f"/api/eval/conversations/{conv_id}/messages", json={"text": "Yes, correct"})
    assert r_after_take.status_code == 200
    assert r_after_take.json()["messages"] == []

    # 4. Timeline & metrics recorded
    detail = client.get(f"/api/ops/conversations/{conv_id}").json()
    event_types = [e["event_type"] for e in detail["timeline"]]
    assert "NDR_FETCHED" in event_types
    assert "HUMAN_TAKEOVER" in event_types
