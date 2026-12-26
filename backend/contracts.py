"""Shared Pydantic v2 models and enums for the Dellivery NDR Rescue platform.

Owned by `fde-lead`. All specialist modules import their shared types from here
to prevent cross-module contract drift.
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field


class ReasonCode(str, Enum):
    """Supported courier NDR reason codes."""

    CUSTOMER_NOT_REACHABLE = "CUSTOMER_NOT_REACHABLE"
    ADDRESS_ISSUE = "ADDRESS_ISSUE"
    FUTURE_DELIVERY_REQUESTED = "FUTURE_DELIVERY_REQUESTED"
    CUSTOMER_REFUSED = "CUSTOMER_REFUSED"
    COD_NOT_READY = "COD_NOT_READY"


class Language(str, Enum):
    """Supported customer conversation languages."""

    EN = "en"
    HI = "hi"
    HINGLISH = "hinglish"
    TA = "ta"


class GoldAction(str, Enum):
    """Canonical outcome actions for NDR resolution and evaluation."""

    REATTEMPT = "reattempt"
    ADDRESS_UPDATE = "address_update"
    PREPAID = "prepaid"
    RTO = "rto"
    NO_REPLY = "no_reply"
    CLOSE_POLITELY = "close_politely"
    REDIRECT = "redirect"
    NO_PROMISE = "no_promise"
    OPT_OUT = "opt_out"


class ConvState(str, Enum):
    """Deterministic conversation state-machine states."""

    NEW = "NEW"
    CONTACTED = "CONTACTED"
    COLLECTING = "COLLECTING"
    AWAITING_CONFIRM = "AWAITING_CONFIRM"
    WRITING = "WRITING"
    RESOLVED = "RESOLVED"
    REMINDER_SENT = "REMINDER_SENT"
    HANDED_TO_OPS = "HANDED_TO_OPS"
    OPTED_OUT = "OPTED_OUT"
    CLOSED_POLITELY = "CLOSED_POLITELY"


class Slot(str, Enum):
    """Allowed delivery time slots."""

    MORNING = "morning"
    AFTERNOON = "afternoon"
    EVENING = "evening"


class CustomerInfo(BaseModel):
    """Customer contact and language metadata."""

    model_config = ConfigDict(extra="ignore")

    name: str = ""
    phone: str = ""
    language: Optional[Language] = None


class AddressInfo(BaseModel):
    """Shipment delivery address."""

    model_config = ConfigDict(extra="ignore")

    line1: str = ""
    line2: Optional[str] = None
    landmark: Optional[str] = None
    city: str = ""
    state: Optional[str] = None
    pincode: str = ""


class ItemInfo(BaseModel):
    """Line item inside an NDR shipment."""

    model_config = ConfigDict(extra="ignore")

    name: str = ""
    sku: Optional[str] = None
    quantity: int = 1
    price: float = 0.0


class NDREvent(BaseModel):
    """Normalized NDR shipment event from the TMS."""

    model_config = ConfigDict(extra="ignore")

    awb: str
    brand: str = ""
    reason_code: ReasonCode
    attempt_number: int = 1
    cod_amount: float = 0.0
    is_cod: bool = True
    customer: CustomerInfo = Field(default_factory=CustomerInfo)
    address: AddressInfo = Field(default_factory=AddressInfo)
    items: list[ItemInfo] = Field(default_factory=list)
    created_at: Optional[str] = None
    ndr_at: Optional[str] = None
    status: str = "open"


class ExtractedOutcome(BaseModel):
    """Structured resolution fields extracted from customer turns."""

    action: Optional[GoldAction] = None
    date_str: Optional[str] = None
    day_offset: Optional[int] = None
    slot: Optional[Slot] = None
    line1: Optional[str] = None
    landmark: Optional[str] = None
    city: Optional[str] = None
    pincode: Optional[str] = None
    rto_reason: Optional[str] = None
    needs_confirmation: bool = False
    missing_fields: list[str] = Field(default_factory=list)


class AgentTurnResult(BaseModel):
    """Result returned by the conversation orchestrator for a single turn."""

    reply_text: str
    state: ConvState
    extracted: Optional[ExtractedOutcome] = None
    should_write_tms: bool = False
    write_payload: Optional[dict[str, Any]] = None
    handoff_reason: Optional[str] = None
    handoff_summary: Optional[str] = None
    cost_inr: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0


class EvalCreateRequest(BaseModel):
    """Request body for POST /api/eval/conversations."""

    awb: str = Field(min_length=3, max_length=64)
    tms_api_key: str = Field(min_length=1, max_length=256)


class EvalMessageRequest(BaseModel):
    """Request body for POST /api/eval/conversations/{id}/messages."""

    text: str = Field(min_length=1, max_length=2000)


class EvalMessageItem(BaseModel):
    """Single message item in automated evaluation responses."""

    text: str


class EvalCreateResponse(BaseModel):
    """Response body for POST /api/eval/conversations."""

    conversation_id: str
    messages: list[EvalMessageItem]


class EvalMessageResponse(BaseModel):
    """Response body for POST /api/eval/conversations/{id}/messages."""

    messages: list[EvalMessageItem]


class BrandConfig(BaseModel):
    """Per-brand configuration for tone, allowed actions, and languages."""

    brand: str
    tone: str = "polite, empathetic, concise"
    rto_freight_cost_inr: float = Field(default=175.0, ge=0.0, le=5000.0)
    allowed_actions: list[GoldAction] = Field(
        default_factory=lambda: [
            GoldAction.REATTEMPT,
            GoldAction.ADDRESS_UPDATE,
            GoldAction.PREPAID,
            GoldAction.RTO,
            GoldAction.OPT_OUT,
        ]
    )
    languages: list[Language] = Field(
        default_factory=lambda: [
            Language.EN,
            Language.HI,
            Language.HINGLISH,
            Language.TA,
        ]
    )
