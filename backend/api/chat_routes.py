"""Live WhatsApp-style Customer Simulator API routes."""

from __future__ import annotations

import os
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from backend.agent.date_parser import extract_address_fields
from backend.agent.orchestrator import NDROrchestrator
from backend.contracts import ConvState, ExtractedOutcome, Language, NDREvent, ReasonCode
from backend.db.repository import NDRRepository
from backend.safety.pii import mask_pii
from backend.tms.client import TMSClient, TMSClientError, validate_awb
from backend.tms.writeback import WriteBackService

router = APIRouter(prefix="/api/chat", tags=["chat-simulator"])


def get_repo() -> NDRRepository:
    raise RuntimeError("Repository dependency not configured")


class ChatStartRequest(BaseModel):
    awb: Optional[str] = None
    reason_code: ReasonCode = ReasonCode.CUSTOMER_NOT_REACHABLE
    language: Optional[Language] = Language.EN
    brand: str = "Wakefit"
    customer_name: str = "Customer"


class ChatMessageRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


@router.post("/start")
async def start_chat(
    req: ChatStartRequest,
    repo: NDRRepository = Depends(get_repo),
) -> dict[str, Any]:
    safe_awb = None
    if req.awb:
        try:
            safe_awb = validate_awb(req.awb)
        except TMSClientError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    ndr = repo.get_ndr(safe_awb) if safe_awb else None
    if not ndr:
        awb = safe_awb or f"DLVDEMO{os.getpid()}"
        ndr = NDREvent(
            awb=awb,
            brand=req.brand,
            reason_code=req.reason_code,
            attempt_number=1,
            cod_amount=799.0,
            is_cod=True,
            customer={"name": req.customer_name, "phone": "9876543210", "language": req.language},
            address={"line1": "108 Civil Lines", "city": "Bengaluru", "pincode": "560038"},
        )
        repo.upsert_ndr(ndr)

    orchestrator = NDROrchestrator()
    turn = await orchestrator.start_conversation(ndr, brand_config=repo.get_brand_config(ndr.brand))
    conv_id = repo.create_conversation(ndr, state=turn.state)
    repo.add_message(conv_id, "agent", turn.reply_text)
    repo.add_shipment_event(ndr.awb, "CHAT_STARTED", f"Simulator conversation {conv_id} opened")
    return {"conversation_id": conv_id, "awb": ndr.awb, "messages": [{"sender": "agent", "text": turn.reply_text}]}


@router.post("/{conv_id}/message")
async def send_chat_message(
    conv_id: str,
    req: ChatMessageRequest,
    repo: NDRRepository = Depends(get_repo),
) -> dict[str, Any]:
    conv = repo.get_conversation(conv_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")

    awb = conv["awb"]
    ndr = repo.get_ndr(awb)
    if not ndr:
        raise HTTPException(status_code=404, detail="NDR not found")

    parsed_addr = extract_address_fields(req.text)
    masked_user, _ = mask_pii(req.text, phone=ndr.customer.phone, address=parsed_addr.get("line1") or ndr.address.line1)
    repo.add_message(conv_id, "customer", masked_user)

    if repo.is_opted_out(awb) or conv["state"] == ConvState.OPTED_OUT.value:
        return {"state": conv["state"], "messages": []}

    if conv["human_takeover"]:
        return {"state": conv["state"], "messages": []}

    api_key = os.getenv("TMS_API_KEY", "").strip()
    base_url = os.getenv("TMS_BASE_URL", "https://d2fx6o52qv8n2b.cloudfront.net")

    async def _check_pin(pin: str) -> bool:
        if not api_key:
            return len(pin) == 6 and pin.isdigit()
        tms = TMSClient(base_url=base_url, api_key=api_key)
        wb = WriteBackService(tms_client=tms, repo=repo)
        return await wb.is_pincode_serviceable(pin)

    max_cap = max(1, int(os.getenv("MAX_SLOT_CAPACITY", "30")))
    orchestrator = NDROrchestrator(
        pincode_checker=_check_pin,
        slot_load_checker=repo.count_slot_bookings,
        max_slot_capacity=max_cap,
    )
    collected = ExtractedOutcome.model_validate_json(conv["collected_json"])
    next_turn = int(conv["turn_count"]) + 1
    result = await orchestrator.handle_turn(
        ndr=ndr,
        state=ConvState(conv["state"]),
        collected=collected,
        history=repo.get_messages(conv_id),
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
        if api_key:
            tms = TMSClient(base_url=base_url, api_key=api_key)
            wb = WriteBackService(tms_client=tms, repo=repo)
            try:
                wb_res = await wb.execute_write(awb, action, result.write_payload or {})
                repo.add_shipment_event(awb, f"TMS_WRITE_{action.value.upper()}", str(wb_res.get("status")))
            except TMSClientError as exc:
                repo.add_shipment_event(awb, "TMS_WRITE_FAILED", str(exc))
                final_state = ConvState.HANDED_TO_OPS
                handoff_reason = "tms_write_failed"
                handoff_summary = f"TMS write failed for {awb} ({action.value}): {exc}"
        else:
            repo.add_shipment_event(awb, f"LOCAL_SIM_WRITE_{action.value.upper()}", "Simulated local write (no TMS_API_KEY)")

    repo.update_conversation_state(
        conv_id=conv_id,
        state=final_state,
        collected=result.extracted,
        turn_count=next_turn,
        outcome_action=outcome_action,
        handoff_reason=handoff_reason,
        handoff_summary=handoff_summary,
    )
    return {"state": final_state.value, "messages": [{"sender": "agent", "text": result.reply_text}]}


@router.post("/{conv_id}/simulate-no-reply")
async def simulate_no_reply(conv_id: str, repo: NDRRepository = Depends(get_repo)) -> dict[str, Any]:
    conv = repo.get_conversation(conv_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    ndr = repo.get_ndr(conv["awb"])
    if not ndr:
        raise HTTPException(status_code=404, detail="NDR not found")
    orchestrator = NDROrchestrator()
    res = await orchestrator.handle_no_reply_timeout(ndr, ConvState(conv["state"]))
    repo.add_message(conv_id, "agent", res.reply_text)
    if res.handoff_reason:
        repo.add_shipment_event(ndr.awb, "NO_REPLY_ESCALATION", res.handoff_reason)
    repo.update_conversation_state(conv_id, res.state, handoff_reason=res.handoff_reason, handoff_summary=res.handoff_summary)
    return {"state": res.state.value, "messages": [{"sender": "agent", "text": res.reply_text}]}
