"""Automated evaluation hooks matching exact assessment contract."""

from __future__ import annotations

import os
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException

from backend.agent.date_parser import extract_address_fields
from backend.agent.orchestrator import NDROrchestrator
from backend.contracts import (
    ConvState,
    EvalCreateRequest,
    EvalCreateResponse,
    EvalMessageItem,
    EvalMessageRequest,
    EvalMessageResponse,
    ExtractedOutcome,
)
from backend.db.repository import NDRRepository
from backend.safety.pii import mask_pii
from backend.tms.client import TMSClient, TMSClientError, normalize_tms_ndr, validate_awb
from backend.tms.writeback import WriteBackService

router = APIRouter(prefix="/api/eval", tags=["eval-hooks"])


def _ensure_enabled() -> None:
    if os.getenv("ENABLE_EVAL_HOOKS", "true").lower() != "true":
        raise HTTPException(status_code=404, detail="Eval hooks disabled")


def get_repo() -> NDRRepository:
    raise RuntimeError("Repository dependency not configured")


@router.post("/conversations", response_model=EvalCreateResponse)
async def create_eval_conversation(
    req: EvalCreateRequest,
    repo: NDRRepository = Depends(get_repo),
) -> EvalCreateResponse:
    _ensure_enabled()
    try:
        safe_awb = validate_awb(req.awb)
    except TMSClientError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    base_url = os.getenv("TMS_BASE_URL", "https://d2fx6o52qv8n2b.cloudfront.net")
    tms = TMSClient(base_url=base_url, api_key=req.tms_api_key)

    raw_ndr: Optional[dict] = None
    try:
        raw_ndr = await tms.get_ndr_by_awb(safe_awb)
    except TMSClientError as exc:
        raise HTTPException(status_code=502, detail=f"TMS lookup failed: {exc}") from exc

    if not raw_ndr:
        raise HTTPException(status_code=404, detail=f"NDR not found for AWB {req.awb}")

    ndr = normalize_tms_ndr(raw_ndr)
    repo.upsert_ndr(ndr)
    repo.add_shipment_event(ndr.awb, "NDR_FETCHED", f"Reason: {ndr.reason_code.value}, Attempt: {ndr.attempt_number}")

    orchestrator = NDROrchestrator()
    brand_cfg = repo.get_brand_config(ndr.brand)
    turn = await orchestrator.start_conversation(ndr, brand_config=brand_cfg)

    conv_id = repo.create_conversation(ndr, state=turn.state, tms_api_key_ref=req.tms_api_key)
    repo.add_message(conv_id, "agent", turn.reply_text)
    repo.add_shipment_event(ndr.awb, "CHAT_STARTED", f"Conversation {conv_id} opened")

    return EvalCreateResponse(
        conversation_id=conv_id,
        messages=[EvalMessageItem(text=turn.reply_text)],
    )


@router.post("/conversations/{conv_id}/messages", response_model=EvalMessageResponse)
async def post_eval_message(
    conv_id: str,
    req: EvalMessageRequest,
    repo: NDRRepository = Depends(get_repo),
) -> EvalMessageResponse:
    _ensure_enabled()
    conv = repo.get_conversation(conv_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")

    awb = conv["awb"]
    ndr = repo.get_ndr(awb)
    if not ndr:
        raise HTTPException(status_code=404, detail="NDR event not found")

    parsed_addr = extract_address_fields(req.text)
    masked_user, _ = mask_pii(req.text, phone=ndr.customer.phone, address=parsed_addr.get("line1") or ndr.address.line1)
    repo.add_message(conv_id, "customer", masked_user)

    if repo.is_opted_out(awb) or conv["state"] == ConvState.OPTED_OUT.value:
        return EvalMessageResponse(messages=[])

    if conv["human_takeover"]:
        repo.add_shipment_event(awb, "CUSTOMER_MSG_HUMAN_MODE", "AI paused during human takeover")
        return EvalMessageResponse(messages=[])

    base_url = os.getenv("TMS_BASE_URL", "https://d2fx6o52qv8n2b.cloudfront.net")
    api_key = conv.get("tms_api_key_ref") or os.getenv("TMS_API_KEY", "")
    tms = TMSClient(base_url=base_url, api_key=api_key)
    writeback = WriteBackService(tms_client=tms, repo=repo)

    async def _check_pin(pin: str) -> bool:
        if not api_key:
            return len(pin) == 6 and pin.isdigit()
        return await writeback.is_pincode_serviceable(pin)

    orchestrator = NDROrchestrator(pincode_checker=_check_pin)
    state = ConvState(conv["state"])
    collected = ExtractedOutcome.model_validate_json(conv["collected_json"])
    history = repo.get_messages(conv_id)
    next_turn = int(conv["turn_count"]) + 1

    result = await orchestrator.handle_turn(
        ndr=ndr,
        state=state,
        collected=collected,
        history=history,
        user_text=req.text,
        turn_count=next_turn,
        brand_config=repo.get_brand_config(ndr.brand),
    )

    masked_agent, _ = mask_pii(
        result.reply_text,
        phone=ndr.customer.phone,
        address=(result.extracted.line1 if result.extracted and result.extracted.line1 else ndr.address.line1),
    )
    repo.add_message(conv_id, "agent", masked_agent)
    if result.cost_inr > 0 or result.prompt_tokens > 0:
        repo.record_llm_cost(conv_id, result.prompt_tokens, result.completion_tokens, result.cost_inr)

    final_state = result.state
    handoff_reason = result.handoff_reason
    handoff_summary = result.handoff_summary
    outcome_action = result.extracted.action.value if result.extracted and result.extracted.action else None

    if result.should_write_tms and result.extracted and result.extracted.action:
        action = result.extracted.action
        if action.value == "opt_out":
            repo.set_opt_out(awb, ndr.customer.phone)
        try:
            wb_res = await writeback.execute_write(awb, action, result.write_payload or {})
            repo.add_shipment_event(awb, f"TMS_WRITE_{action.value.upper()}", str(wb_res.get("status")))
        except TMSClientError as exc:
            repo.add_shipment_event(awb, "TMS_WRITE_FAILED", str(exc))
            final_state = ConvState.HANDED_TO_OPS
            handoff_reason = "tms_write_failed"
            handoff_summary = f"TMS write failed for {awb} ({action.value}): {exc}"

    if handoff_reason:
        repo.add_shipment_event(awb, "OPS_HANDOFF", handoff_reason)

    repo.update_conversation_state(
        conv_id=conv_id,
        state=final_state,
        collected=result.extracted,
        turn_count=next_turn,
        outcome_action=outcome_action,
        handoff_reason=handoff_reason,
        handoff_summary=handoff_summary,
    )

    return EvalMessageResponse(messages=[EvalMessageItem(text=result.reply_text)])
