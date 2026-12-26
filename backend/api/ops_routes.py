"""Ops Console, Brand Config (G2), and TMS Sync API routes (M5)."""

from __future__ import annotations

import hmac
import json
import os
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field

from backend.agent.orchestrator import NDROrchestrator
from backend.contracts import BrandConfig, ConvState, NDREvent
from backend.db.repository import NDRRepository
from backend.safety.pii import mask_pii
from backend.tms.client import TMSClient, TMSClientError, normalize_tms_ndr


def require_ops_auth(
    authorization: Optional[str] = Header(default=None),
    x_ops_key: Optional[str] = Header(default=None),
) -> None:
    """Enforce OPS_API_KEY when configured in environment."""
    expected = os.getenv("OPS_API_KEY", "").strip()
    if not expected:
        return
    token = ""
    if x_ops_key:
        token = x_ops_key.strip()
    elif authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    if not token or not hmac.compare_digest(token, expected):
        raise HTTPException(status_code=401, detail="Unauthorized Ops access")


router = APIRouter(prefix="/api", tags=["ops"], dependencies=[Depends(require_ops_auth)])


def get_repo() -> NDRRepository:
    raise RuntimeError("Repository dependency not configured")


class HumanReplyRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


@router.get("/ops/conversations")
async def list_ops_conversations(
    status: Optional[str] = None,
    reason_code: Optional[str] = None,
    language: Optional[str] = None,
    brand: Optional[str] = None,
    repo: NDRRepository = Depends(get_repo),
) -> dict[str, Any]:
    items = repo.list_conversations(status=status, reason_code=reason_code, language=language, brand=brand)
    return {"items": items}


@router.get("/ops/conversations/{conv_id}")
async def get_ops_conversation_detail(
    conv_id: str,
    repo: NDRRepository = Depends(get_repo),
) -> dict[str, Any]:
    conv = repo.get_conversation(conv_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    safe_conv = dict(conv)
    safe_conv.pop("tms_api_key_ref", None)
    return {
        "conversation": safe_conv,
        "messages": repo.get_messages(conv_id),
        "timeline": repo.get_timeline(conv["awb"]),
        "ndr": repo.get_ndr(conv["awb"]),
    }


@router.post("/ops/conversations/{conv_id}/takeover")
async def takeover_conversation(
    conv_id: str,
    active: bool = True,
    repo: NDRRepository = Depends(get_repo),
) -> dict[str, Any]:
    conv = repo.get_conversation(conv_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    repo.set_human_takeover(conv_id, active=active)
    if active:
        repo.update_conversation_state(conv_id, ConvState.HANDED_TO_OPS, handoff_reason="manual_ops_takeover")
    repo.add_shipment_event(conv["awb"], "HUMAN_TAKEOVER", f"Ops takeover set to {active}")
    return {"status": "ok", "human_takeover": active}


@router.post("/ops/conversations/{conv_id}/reply")
async def human_ops_reply(
    conv_id: str,
    req: HumanReplyRequest,
    repo: NDRRepository = Depends(get_repo),
) -> dict[str, Any]:
    conv = repo.get_conversation(conv_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    ndr = repo.get_ndr(conv["awb"])
    masked_reply, _ = mask_pii(
        req.text,
        phone=ndr.customer.phone if ndr else None,
        address=ndr.address.line1 if ndr else None,
    )
    repo.set_human_takeover(conv_id, active=True)
    repo.add_message(conv_id, "ops_human", masked_reply)
    repo.add_shipment_event(conv["awb"], "OPS_HUMAN_REPLY", "Manual message sent by Ops desk")
    return {"status": "sent"}


@router.get("/ops/metrics")
async def get_ops_metrics(repo: NDRRepository = Depends(get_repo)) -> dict[str, Any]:
    return repo.get_metrics()


@router.get("/ops/dispatch-plan")
async def get_ops_dispatch_plan(
    pincode: Optional[str] = None,
    slot: Optional[str] = None,
    repo: NDRRepository = Depends(get_repo),
) -> dict[str, Any]:
    return repo.get_dispatch_plan(pincode=pincode, slot=slot)


class VoiceCallbackRequest(BaseModel):
    awb: str = Field(min_length=3, max_length=64)
    call_status: str = Field(min_length=1, max_length=64)
    dtmf_digit: Optional[str] = Field(default=None, max_length=8)


@router.post("/ops/webhook/voice/status")
async def voice_status_callback(
    req: VoiceCallbackRequest,
    repo: NDRRepository = Depends(get_repo),
) -> dict[str, Any]:
    """Inbound telephony status callback (Twilio/Exotel) logging voice outcome to timeline."""
    from backend.tms.client import validate_awb

    safe_awb = validate_awb(req.awb)
    detail = f"status={req.call_status}" + (f", dtmf={req.dtmf_digit}" if req.dtmf_digit else "")
    repo.add_shipment_event(safe_awb, "VOICE_CALLBACK", detail)
    return {"status": "recorded", "awb": safe_awb, "detail": detail}


@router.get("/brands/{brand}", response_model=BrandConfig)
async def get_brand_config(brand: str, repo: NDRRepository = Depends(get_repo)) -> BrandConfig:
    return repo.get_brand_config(brand)


@router.put("/brands/{brand}", response_model=BrandConfig)
async def update_brand_config(
    brand: str, cfg: BrandConfig, repo: NDRRepository = Depends(get_repo)
) -> BrandConfig:
    cfg.brand = brand
    repo.upsert_brand_config(cfg)
    return cfg


async def _seed_conversation_if_missing(repo: NDRRepository, ndr: NDREvent) -> bool:
    if repo.has_conversation_for_awb(ndr.awb):
        return False
    orchestrator = NDROrchestrator()
    turn = await orchestrator.start_conversation(ndr, brand_config=repo.get_brand_config(ndr.brand))
    conv_id = repo.create_conversation(ndr, state=turn.state)
    repo.add_message(conv_id, "agent", turn.reply_text)
    repo.add_shipment_event(ndr.awb, "NDR_FETCHED", f"Reason: {ndr.reason_code.value}, Attempt: {ndr.attempt_number}")
    repo.add_shipment_event(ndr.awb, "CHAT_STARTED", f"Conversation {conv_id} opened")
    return True


@router.post("/ndr/sync")
async def sync_ndrs(
    limit: int = Query(default=20, ge=1, le=200),
    repo: NDRRepository = Depends(get_repo),
) -> dict[str, Any]:
    """Poll open NDRs from TMS sandbox (or local ndr_events.jsonl) and open conversations."""
    api_key = os.getenv("TMS_API_KEY", "").strip()
    synced = 0
    started = 0
    if api_key:
        base_url = os.getenv("TMS_BASE_URL", "https://d2fx6o52qv8n2b.cloudfront.net")
        tms = TMSClient(base_url=base_url, api_key=api_key)
        try:
            raw_list = await tms.poll_open_ndrs(max_pages=2)
            for raw in raw_list[:limit]:
                ndr = normalize_tms_ndr(raw)
                repo.upsert_ndr(ndr)
                synced += 1
                if await _seed_conversation_if_missing(repo, ndr):
                    started += 1
            return {"source": "tms_sandbox", "synced": synced, "conversations_started": started}
        except TMSClientError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    sample_path = Path("ndr_events.jsonl")
    if sample_path.exists():
        with sample_path.open(encoding="utf-8") as f:
            for idx, line in enumerate(f):
                if idx >= limit:
                    break
                ndr = normalize_tms_ndr(json.loads(line))
                repo.upsert_ndr(ndr)
                synced += 1
                if await _seed_conversation_if_missing(repo, ndr):
                    started += 1
    return {"source": "local_seed", "synced": synced, "conversations_started": started}


async def sweep_no_reply_timeouts(repo: NDRRepository, timeout_minutes: int = 15) -> dict[str, int]:
    """Send max 1 reminder (plus voice fallback) or escalate stale silent conversations to Ops."""
    stale = repo.list_stale_no_reply_conversations(timeout_minutes=timeout_minutes)
    reminded = 0
    escalated = 0
    orchestrator = NDROrchestrator()
    for conv in stale:
        ndr = repo.get_ndr(conv["awb"])
        if not ndr:
            continue
        state = ConvState(conv["state"])
        res = await orchestrator.handle_no_reply_timeout(
            ndr,
            state,
            brand_config=repo.get_brand_config(ndr.brand),
        )
        repo.add_message(conv["id"], "agent", res.reply_text)
        repo.update_conversation_state(
            conv_id=conv["id"],
            state=res.state,
            handoff_reason=res.handoff_reason,
            handoff_summary=res.handoff_summary,
        )
        if res.state == ConvState.REMINDER_SENT:
            reminded += 1
            repo.add_shipment_event(ndr.awb, "REMINDER_SENT", "1st no-reply reminder sent")
        elif res.state == ConvState.HANDED_TO_OPS:
            escalated += 1
            voice_detail = f"Automated voice call fallback triggered for {ndr.awb} after no reply to reminder"
            voice_url = os.getenv("VOICE_WEBHOOK_URL", "").strip()
            if voice_url:
                import httpx

                try:
                    async with httpx.AsyncClient(timeout=5.0) as hc:
                        vr = await hc.post(
                            voice_url,
                            json={
                                "awb": ndr.awb,
                                "brand": ndr.brand,
                                "reason_code": ndr.reason_code.value,
                                "language": ndr.customer.language.value if ndr.customer.language else "en",
                            },
                        )
                        voice_detail = f"Outbound voice webhook HTTP {vr.status_code} for {ndr.awb}"
                except Exception as exc:
                    voice_detail = f"Outbound voice webhook error for {ndr.awb}: {exc}"
            repo.add_shipment_event(ndr.awb, "OUTBOUND_VOICE_CALL", voice_detail)
            repo.add_shipment_event(ndr.awb, "OPS_HANDOFF", res.handoff_reason or "voice_fallback_and_ops_handoff")
    return {"reminded": reminded, "escalated": escalated}
