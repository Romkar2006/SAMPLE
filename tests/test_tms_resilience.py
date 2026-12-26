"""Adversarial chaos & resilience tests for the TMS Gateway (M2 + M4)."""

from __future__ import annotations

import json
import sqlite3

import httpx
import pytest

from backend.contracts import GoldAction
from backend.db.database import init_db
from backend.db.repository import NDRRepository
from backend.tms.client import TMSClient, TMSClientError
from backend.tms.writeback import WriteBackService, make_idempotency_key


@pytest.mark.asyncio
async def test_tms_retries_5xx_and_429_and_never_retries_4xx():
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            return httpx.Response(500, json={"error": "flaky"})
        if calls["count"] == 2:
            return httpx.Response(429, headers={"Retry-After": "0.01"}, json={"error": "rate"})
        return httpx.Response(200, json={"awb": "DLV123", "status": "open"})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        client = TMSClient("https://tms.local", "key-1", http_client=http_client, base_backoff=0.01)
        data = await client.get_shipment("DLV123")
        assert data["awb"] == "DLV123"
        assert calls["count"] == 3

    def bad_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": "bad request"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(bad_handler)) as http_client:
        client = TMSClient("https://tms.local", "key-1", http_client=http_client, base_backoff=0.01)
        with pytest.raises(TMSClientError) as exc:
            await client.get_shipment("DLV123")
        assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_dropped_write_response_verifies_via_read_without_double_booking():
    write_attempts = {"post": 0, "keys": []}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path.endswith("/reattempt"):
            write_attempts["post"] += 1
            write_attempts["keys"].append(request.headers.get("Idempotency-Key"))
            raise httpx.ReadTimeout("Dropped response after TMS committed write")
        if request.method == "GET" and request.url.path == "/v1/shipments/DLV999":
            return httpx.Response(200, json={"awb": "DLV999", "reattempt_date": "2026-12-26"})
        return httpx.Response(404)

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    init_db(conn)
    repo = NDRRepository(conn)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        client = TMSClient("https://tms.local", "key-1", http_client=http_client, base_backoff=0.01)
        wb = WriteBackService(client, repo=repo)
        res = await wb.execute_write(
            "DLV999",
            GoldAction.REATTEMPT,
            {"date": "2026-12-26", "slot": "morning", "note": "test"},
        )
        assert res["status"] == "written"
        assert write_attempts["post"] == 1  # Never resent after read verified it landed!

        # Second identical call is deduped locally by write-ahead idempotency record
        res2 = await wb.execute_write(
            "DLV999",
            GoldAction.REATTEMPT,
            {"date": "2026-12-26", "slot": "morning", "note": "test"},
        )
        assert res2["status"] == "deduped"
        assert write_attempts["post"] == 1


@pytest.mark.asyncio
async def test_address_write_rejects_unserviceable_pincode():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/pincodes/999999":
            return httpx.Response(200, json={"pincode": "999999", "serviceable": False})
        raise AssertionError("Address POST must not be called for unserviceable pincode!")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        client = TMSClient("https://tms.local", "key-1", http_client=http_client, base_backoff=0.01)
        wb = WriteBackService(client)
        with pytest.raises(TMSClientError) as exc:
            await wb.execute_write(
                "DLV555",
                GoldAction.ADDRESS_UPDATE,
                {"line1": "Flat 1", "landmark": "Park", "city": "Delhi", "pincode": "999999"},
            )
        assert exc.value.status_code == 422


def test_deterministic_idempotency_key():
    k1 = make_idempotency_key("AWB1", "reattempt", {"slot": "morning", "date": "2026-12-26"})
    k2 = make_idempotency_key("AWB1", "reattempt", {"date": "2026-12-26", "slot": "morning"})
    assert k1 == k2


@pytest.mark.asyncio
async def test_get_ndr_by_awb_filters_matching_awb():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/ndr":
            page = request.url.params.get("page", "1")
            if page == "1":
                return httpx.Response(
                    200,
                    json={
                        "items": [{"awb": "WRONG_FIRST_AWB"}, {"awb": "OTHER_AWB"}],
                        "next_page": 2,
                    },
                )
            return httpx.Response(200, json={"items": [{"awb": "TARGET_AWB", "status": "open"}]})
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        client = TMSClient("https://tms.local", "key-1", http_client=http_client, base_backoff=0.01)
        item = await client.get_ndr_by_awb("TARGET_AWB")
        assert item is not None
        assert item["awb"] == "TARGET_AWB"
