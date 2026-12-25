"""Write-ahead idempotent TMS write-back service (M4)."""

from __future__ import annotations

import hashlib
import json
from typing import Any, Optional, Protocol

from backend.contracts import GoldAction
from backend.tms.client import TMSClient, TMSClientError, validate_awb, validate_pincode


class IdempotencyRepo(Protocol):
    """Minimal persistence contract for write-ahead idempotency records."""

    def get_idempotency_record(self, key: str) -> Optional[dict[str, Any]]: ...
    def save_idempotency_record(self, key: str, awb: str, action: str, payload_json: str) -> None: ...
    def mark_idempotency_done(self, key: str, response_json: str) -> None: ...


def make_idempotency_key(awb: str, action: str, payload: dict[str, Any]) -> str:
    """Create a deterministic Idempotency-Key per logical (awb, action, payload)."""
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=True)
    digest = hashlib.sha256(f"{awb}:{action}:{canonical}".encode("utf-8")).hexdigest()
    return f"ndr-{awb}-{action}-{digest[:16]}"


class WriteBackService:
    """Executes validated, idempotent TMS mutations with pre-write pincode checks."""

    def __init__(self, tms_client: TMSClient, repo: Optional[IdempotencyRepo] = None) -> None:
        self.tms_client = tms_client
        self.repo = repo

    async def is_pincode_serviceable(self, pincode: str) -> bool:
        try:
            res = await self.tms_client.check_pincode(pincode)
            return bool(res.get("serviceable", False))
        except TMSClientError:
            return False

    async def execute_write(
        self,
        awb: str,
        action: GoldAction,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        """Execute a TMS write-back with write-ahead idempotency and pincode check."""
        safe_awb = validate_awb(awb)
        action_str = action.value

        if action == GoldAction.ADDRESS_UPDATE:
            pincode = validate_pincode(str(payload.get("pincode", "")))
            if not await self.is_pincode_serviceable(pincode):
                raise TMSClientError(f"Pincode {pincode} is not serviceable", status_code=422)
            path = f"/v1/shipments/{safe_awb}/address"
            marker = ("address.pincode", pincode)
        elif action == GoldAction.REATTEMPT:
            path = f"/v1/shipments/{safe_awb}/reattempt"
            marker = ("reattempt_date", payload.get("date"))
        elif action == GoldAction.PREPAID:
            path = f"/v1/shipments/{safe_awb}/payment-mode"
            payload = {"mode": "prepaid"}
            marker = ("payment_mode", "prepaid")
        elif action == GoldAction.RTO:
            path = f"/v1/shipments/{safe_awb}/rto"
            marker = ("status", "rto")
        elif action == GoldAction.OPT_OUT:
            path = f"/v1/shipments/{safe_awb}/opt-out"
            payload = {}
            marker = ("opted_out", True)
        else:
            return {"status": "no_write_required", "action": action_str}

        key = make_idempotency_key(safe_awb, action_str, payload)

        if self.repo is not None:
            existing = self.repo.get_idempotency_record(key)
            if existing and existing.get("status") == "done":
                return {"status": "deduped", "idempotency_key": key}
            if not existing:
                self.repo.save_idempotency_record(key, safe_awb, action_str, json.dumps(payload, sort_keys=True))

        res = await self.tms_client.post_with_idempotency(
            path=path,
            payload=payload,
            idempotency_key=key,
            awb=safe_awb,
            verify_marker=marker,
        )
        if self.repo is not None:
            self.repo.mark_idempotency_done(key, json.dumps(res, ensure_ascii=False))
        return {"status": "written", "idempotency_key": key, "tms_response": res}
