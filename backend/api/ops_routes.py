"""Ops Console, Brand Config (G2), and TMS Sync API routes (M5)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from backend.agent.orchestrator import NDROrchestrator
from backend.contracts import BrandConfig, ConvState, NDREvent
from backend.db.repository import NDRRepository
from backend.tms.client import TMSClient, TMSClientError, normalize_tms_ndr

router = APIRouter(prefix="/api", tags=["ops"])


def get_repo() -> NDRRepository:
    raise RuntimeError("Repository dependency not configured")


class HumanReplyRequest(BaseModel):
    text: str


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
    return {
        "conversation": conv,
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
    repo.set_human_takeover(conv_id, active=True)
    repo.add_message(conv_id, "ops_human", req.text)
    repo.add_shipment_event(conv["awb"], "OPS_HUMAN_REPLY", "Manual message sent by Ops desk")
    return {"status": "sent"}


@router.get("/ops/metrics")
async def get_ops_metrics(repo: NDRRepository = Depends(get_repo)) -> dict[str, Any]:
    return repo.get_metrics()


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
    limit: int = 20,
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
