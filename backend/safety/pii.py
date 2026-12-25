"""PII redaction and tokenization before any external LLM prompt or log (M6)."""

from __future__ import annotations

import re
from typing import Optional

_PHONE_RE = re.compile(r"(?<!\d)(?:\+91[\s-]?)?[6-9]\d{9}(?!\d)")


def mask_pii(
    text: str,
    phone: Optional[str] = None,
    address: Optional[str] = None,
) -> tuple[str, dict[str, str]]:
    """Mask customer phone numbers and street addresses into deterministic tokens."""
    token_map: dict[str, str] = {}
    masked = text

    if phone and phone.strip():
        clean_phone = phone.strip()
        if clean_phone in masked:
            token_map["[PHONE]"] = clean_phone
            masked = masked.replace(clean_phone, "[PHONE]")

    def _replace_phone(match: re.Match[str]) -> str:
        val = match.group(0)
        token_map.setdefault("[PHONE]", val)
        return "[PHONE]"

    masked = _PHONE_RE.sub(_replace_phone, masked)

    if address and address.strip() and len(address.strip()) > 5:
        addr_clean = address.strip()
        if addr_clean in masked:
            token_map["[ADDRESS]"] = addr_clean
            masked = masked.replace(addr_clean, "[ADDRESS]")

    return masked, token_map


def unmask_pii(text: str, token_map: dict[str, str]) -> str:
    """Restore masked tokens locally after LLM processing."""
    restored = text
    for token, original in token_map.items():
        restored = restored.replace(token, original)
    return restored
