"""Deterministic IST date, slot, and Indian address/pincode parsers."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from backend.contracts import Slot

IST = timezone(timedelta(hours=5, minutes=30))


def parse_reattempt_request(text: str, now_ist: Optional[datetime] = None) -> dict[str, Any]:
    """Parse day_offset (0..3 IST, no Sundays) and slot (morning/afternoon/evening)."""
    now = now_ist or datetime.now(IST)
    lower = text.lower()

    sunday_rejected = bool(
        re.search(r"\b(sunday|ravivar|itwaar)\b", lower)
        or "रविवार" in text
        or "ஞாயிறு" in text
    )

    day_offset: Optional[int] = None
    out_of_range = False

    if re.search(r"\b(today|aaj)\b", lower) or "आज" in text or "இன்று" in text:
        day_offset = 0
    elif re.search(r"\b(day\s+after(\s+tomorrow)?|parso)\b", lower) or "परसों" in text or "நாளை மறுநாள்" in text:
        day_offset = 2
    elif re.search(r"\b(tomorrow|kal)\b", lower) or "कल" in text or "நாளை" in text:
        day_offset = 1
    else:
        m_days = re.search(r"\b(?:in\s+)?(\d+)\s*days?\b", lower)
        if m_days:
            val = int(m_days.group(1))
            if 0 <= val <= 3:
                day_offset = val
            else:
                out_of_range = True
        else:
            weekdays = {
                "monday": 0, "mon": 0, "somvar": 0,
                "tuesday": 1, "tue": 1, "mangalvar": 1,
                "wednesday": 2, "wed": 2, "budhvar": 2,
                "thursday": 3, "thu": 3, "guruvar": 3,
                "friday": 4, "fri": 4, "shukravar": 4,
                "saturday": 5, "sat": 5, "shanivar": 5,
            }
            for wname, widx in weekdays.items():
                if re.search(rf"\b{wname}\b", lower):
                    diff = (widx - now.weekday()) % 7
                    if 0 <= diff <= 3:
                        day_offset = diff
                    else:
                        out_of_range = True
                    break

    slot: Optional[Slot] = None
    if re.search(r"\b(morning|subah|am)\b", lower) or "सुबह" in text or "காலை" in text:
        slot = Slot.MORNING
    elif re.search(r"\b(afternoon|dopahar)\b", lower) or "दोपहर" in text or "மதியம்" in text:
        slot = Slot.AFTERNOON
    elif re.search(r"\b(evening|shaam|sham|pm)\b", lower) or "शाम" in text or "மாலை" in text:
        slot = Slot.EVENING

    date_str: Optional[str] = None
    if day_offset is not None:
        target = (now + timedelta(days=day_offset)).date()
        if target.weekday() == 6:  # Sunday
            sunday_rejected = True
            day_offset = None
        else:
            date_str = target.isoformat()

    return {
        "date_str": date_str,
        "day_offset": day_offset,
        "slot": slot,
        "sunday_rejected": sunday_rejected,
        "out_of_range": out_of_range,
    }


def extract_address_fields(text: str) -> dict[str, Optional[str]]:
    """Extract line1, landmark, and 6-digit pincode (flagging malformed pincodes)."""
    pin_match = re.search(r"\b([1-9]\d{5})\b", text)
    pincode = pin_match.group(1) if pin_match else None

    invalid_pincode: Optional[str] = None
    if not pincode:
        bad_pin = re.search(
            r"(?:pincode|pin\s*code|पिनकोड|பின்கோடு|pin)\s*[:\-]?\s*(\d{3,8})\b",
            text,
            re.IGNORECASE,
        )
        if bad_pin:
            invalid_pincode = bad_pin.group(1)

    landmark: Optional[str] = None
    lm_patterns = (
        r"(?:near|opp(?:osite)?|behind|next\s+to|landmark\s*[:\-]?)\s+([^,\n]+?)(?=,|\s+(?:pincode|pin|பின்கோடு|पिनकोड)|$)",
        r"([^,\n]+?)\s+(?:ke\s+paas|के\s+पास|அருகில்)(?=,|\s|$)",
    )
    for pat in lm_patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            landmark = m.group(1).strip(" .,:-")
            break

    cleaned = re.sub(
        r"^(?:the\s+address\s+is\s+wrong\.?|address\s+galat\s+hai\.?|मेरा\s+पता\s+गलत\s+है\.?|முகவரி\s+தவறு\.?|"
        r"sorry,?|update\s+address\s+to)\s*",
        "",
        text.strip(),
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(
        r",?\s*(?:my\s+|new\s+)?(?:pincode|pin\s*code|पिनकोड|பின்கோடு|pin)\s*[:\-]?\s*(?:is\s+|hai\s+)?\d+.*$",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )
    if landmark:
        cleaned = re.sub(
            rf",?\s*(?:near|opp(?:osite)?|behind|next\s+to|landmark\s*[:\-]?)?\s*{re.escape(landmark)}(?:\s+(?:ke\s+paas|के\s+पास|அருகில்))?",
            "",
            cleaned,
            flags=re.IGNORECASE,
        )
    if pincode:
        cleaned = re.sub(rf"\b{re.escape(pincode)}\b", "", cleaned)
    line1 = cleaned.strip(" .,:-") or None
    has_addr_signal = bool(
        line1
        and (
            re.search(r"\d", line1)
            or "," in line1
            or pincode
            or landmark
            or re.search(
                r"\b(flat|house|plot|sector|block|floor|road|rd|street|st|lane|avenue|nagar|colony|"
                r"apartments?|apt|enclave|vihar|puram|layout|cross|main|marg|gali|chowk|bazar|building|tower|wing|phase)\b",
                line1,
                re.IGNORECASE,
            )
        )
    )
    if line1 and (
        len(line1) < 4
        or not has_addr_signal
        or re.fullmatch(r"[\d\s,.-]+", line1)
        or re.fullmatch(r"(?:my\s+|new\s+|the\s+|is\s+|hai\s*)+", line1, re.IGNORECASE)
    ):
        line1 = None

    return {
        "line1": line1,
        "landmark": landmark,
        "pincode": pincode,
        "invalid_pincode": invalid_pincode,
    }
