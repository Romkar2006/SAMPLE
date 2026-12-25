"""PII redaction and tokenization before any external LLM prompt or log (M6)."""

from __future__ import annotations

import re
from typing import Optional

_PHONE_RE = re.compile(r"(?<!\d)(?:(?:\+?91|0)[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\d)")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")


def mask_pii(
    text: str,
    phone: Optional[str] = None,
    address: Optional[str] = None,
) -> tuple[str, dict[str, str]]:
    """Mask customer phone numbers, emails, and street addresses into deterministic tokens."""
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

    def _replace_email(match: re.Match[str]) -> str:
        val = match.group(0)
        token_map.setdefault("[EMAIL]", val)
        return "[EMAIL]"

    masked = _EMAIL_RE.sub(_replace_email, masked)

    if address and address.strip() and len(address.strip()) > 5:
        addr_clean = address.strip()
        addr_pattern = re.compile(re.escape(addr_clean), re.IGNORECASE)
        m = addr_pattern.search(masked)
        if m:
            token_map["[ADDRESS]"] = m.group(0)
            masked = addr_pattern.sub("[ADDRESS]", masked)

    return masked, token_map


def unmask_pii(text: str, token_map: dict[str, str]) -> str:
    """Restore masked tokens locally after LLM processing."""
    restored = text
    for token, original in token_map.items():
        restored = restored.replace(token, original)
    return restored
