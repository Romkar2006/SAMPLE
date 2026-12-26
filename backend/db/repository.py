"""Repository layer for NDRs, conversations, timelines, idempotency, brand configs, and KPIs."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import statistics
import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from backend.agent.dispatch import compute_dispatch_priority, format_dispatch_note
from backend.contracts import BrandConfig, ConvState, ExtractedOutcome, GoldAction, Language, NDREvent


class NDRRepository:
    """Thread-safe SQLite repository for the Dellivery NDR Rescue platform."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self._lock = threading.RLock()

    def ping(self) -> bool:
        with self._lock:
            row = self.conn.execute("SELECT 1").fetchone()
            return row is not None

    def upsert_ndr(self, ndr: NDREvent) -> None:
        with self._lock:
            self.conn.execute(
                """
                INSERT INTO ndr_events (awb, brand, reason_code, attempt_number, cod_amount, is_cod, preferred_language, payload_json, status, ndr_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(awb) DO UPDATE SET
                    reason_code=excluded.reason_code,
                    attempt_number=excluded.attempt_number,
                    cod_amount=excluded.cod_amount,
                    payload_json=excluded.payload_json,
                    status=excluded.status
                """,
                (
                    ndr.awb,
                    ndr.brand,
                    ndr.reason_code.value,
                    ndr.attempt_number,
                    ndr.cod_amount,
                    1 if ndr.is_cod else 0,
                    ndr.customer.language.value if ndr.customer.language else None,
                    ndr.model_dump_json(),
                    ndr.status,
                    ndr.ndr_at,
                ),
            )
            self.conn.commit()

    def get_ndr(self, awb: str) -> Optional[NDREvent]:
        row = self.conn.execute("SELECT payload_json FROM ndr_events WHERE awb = ?", (awb,)).fetchone()
        if not row:
            return None
        return NDREvent.model_validate_json(row["payload_json"])

    def create_conversation(
        self,
        ndr: NDREvent,
        state: ConvState = ConvState.CONTACTED,
        tms_api_key_ref: Optional[str] = None,
    ) -> str:
        conv_id = f"conv_{uuid.uuid4().hex[:12]}"
        lang = ndr.customer.language.value if ndr.customer.language else Language.EN.value
        with self._lock:
            self.conn.execute(
                """
                INSERT INTO conversations (id, awb, brand, reason_code, language, state, tms_api_key_ref)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (conv_id, ndr.awb, ndr.brand, ndr.reason_code.value, lang, state.value, tms_api_key_ref),
            )
            self.conn.commit()
        return conv_id

    def get_conversation(self, conv_id: str) -> Optional[dict[str, Any]]:
        row = self.conn.execute("SELECT * FROM conversations WHERE id = ?", (conv_id,)).fetchone()
        return dict(row) if row else None

    def has_conversation_for_awb(self, awb: str) -> bool:
        row = self.conn.execute("SELECT 1 FROM conversations WHERE awb = ? LIMIT 1", (awb,)).fetchone()
        return row is not None

    def list_stale_no_reply_conversations(self, timeout_minutes: int = 15) -> list[dict[str, Any]]:
        modifier = f"-{max(0, int(timeout_minutes))} minutes"
        with self._lock:
            rows = self.conn.execute(
                """
                SELECT c.*
                FROM conversations c
                LEFT JOIN (
                    SELECT conversation_id, MAX(created_at) AS last_msg_at
                    FROM messages
                    GROUP BY conversation_id
                ) m ON c.id = m.conversation_id
                WHERE c.human_takeover = 0
                  AND c.state IN ('CONTACTED', 'REMINDER_SENT')
                  AND COALESCE(m.last_msg_at, c.created_at) <= datetime('now', ?)
                """,
                (modifier,),
            ).fetchall()
        return [dict(r) for r in rows]

    def update_conversation_state(
        self,
        conv_id: str,
        state: ConvState,
        collected: Optional[ExtractedOutcome] = None,
        turn_count: Optional[int] = None,
        outcome_action: Optional[str] = None,
        handoff_reason: Optional[str] = None,
        handoff_summary: Optional[str] = None,
    ) -> None:
        resolved_at = (
            datetime.now(timezone.utc).isoformat()
            if state in (ConvState.RESOLVED, ConvState.OPTED_OUT, ConvState.CLOSED_POLITELY)
            else None
        )
        with self._lock:
            self.conn.execute(
                """
                UPDATE conversations
                SET state = ?,
                    collected_json = COALESCE(?, collected_json),
                    turn_count = COALESCE(?, turn_count),
                    outcome_action = COALESCE(?, outcome_action),
                    handoff_reason = COALESCE(?, handoff_reason),
                    handoff_summary = COALESCE(?, handoff_summary),
                    resolved_at = COALESCE(?, resolved_at)
                WHERE id = ?
                """,
                (
                    state.value,
                    collected.model_dump_json() if collected else None,
                    turn_count,
                    outcome_action,
                    handoff_reason,
                    handoff_summary,
                    resolved_at,
                    conv_id,
                ),
            )
            self.conn.commit()

    def set_human_takeover(self, conv_id: str, active: bool = True) -> None:
        with self._lock:
            self.conn.execute(
                "UPDATE conversations SET human_takeover = ? WHERE id = ?",
                (1 if active else 0, conv_id),
            )
            self.conn.commit()

    def add_message(self, conv_id: str, sender: str, text_masked: str) -> None:
        with self._lock:
            self.conn.execute(
                "INSERT INTO messages (conversation_id, sender, text_masked) VALUES (?, ?, ?)",
                (conv_id, sender, text_masked),
            )
            self.conn.commit()

    def get_messages(self, conv_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT id, sender, text_masked, created_at FROM messages WHERE conversation_id = ? ORDER BY id ASC",
            (conv_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def add_shipment_event(self, awb: str, event_type: str, detail: str) -> None:
        with self._lock:
            self.conn.execute(
                "INSERT INTO shipment_events (awb, event_type, detail) VALUES (?, ?, ?)",
                (awb, event_type, detail),
            )
            self.conn.commit()

    def get_timeline(self, awb: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT id, awb, event_type, detail, created_at FROM shipment_events WHERE awb = ? ORDER BY id ASC",
            (awb,),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_idempotency_record(self, key: str) -> Optional[dict[str, Any]]:
        row = self.conn.execute(
            "SELECT * FROM idempotency_records WHERE idempotency_key = ?", (key,)
        ).fetchone()
        return dict(row) if row else None

    def save_idempotency_record(self, key: str, awb: str, action: str, payload_json: str) -> None:
        with self._lock:
            self.conn.execute(
                """
                INSERT OR IGNORE INTO idempotency_records (idempotency_key, awb, action, payload_json, status)
                VALUES (?, ?, ?, ?, 'pending')
                """,
                (key, awb, action, payload_json),
            )
            self.conn.commit()

    def mark_idempotency_done(self, key: str, response_json: str) -> None:
        with self._lock:
            self.conn.execute(
                "UPDATE idempotency_records SET status = 'done', response_json = ? WHERE idempotency_key = ?",
                (response_json, key),
            )
            self.conn.commit()

    def set_opt_out(self, awb: str, phone: str = "") -> None:
        phone_hash = hashlib.sha256(phone.encode("utf-8")).hexdigest() if phone else ""
        with self._lock:
            self.conn.execute(
                "INSERT OR IGNORE INTO opt_outs (awb, phone_hash) VALUES (?, ?)",
                (awb, phone_hash),
            )
            self.conn.commit()

    def is_opted_out(self, awb: str) -> bool:
        row = self.conn.execute("SELECT 1 FROM opt_outs WHERE awb = ?", (awb,)).fetchone()
        return row is not None

    def record_llm_cost(self, conv_id: str, prompt_tokens: int, completion_tokens: int, cost_inr: float) -> None:
        with self._lock:
            self.conn.execute(
                """
                INSERT INTO llm_usage_costs (conversation_id, prompt_tokens, completion_tokens, cost_inr)
                VALUES (?, ?, ?, ?)
                """,
                (conv_id, prompt_tokens, completion_tokens, cost_inr),
            )
            self.conn.commit()

    def list_conversations(
        self,
        status: Optional[str] = None,
        reason_code: Optional[str] = None,
        language: Optional[str] = None,
        brand: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        query = """
            SELECT c.*, n.attempt_number, n.cod_amount,
                   (CASE WHEN n.attempt_number >= 2 THEN 1000 ELSE 0 END + n.cod_amount) AS urgency_score
            FROM conversations c
            LEFT JOIN ndr_events n ON c.awb = n.awb
            WHERE 1=1
        """
        params: list[Any] = []
        if status:
            query += " AND c.state = ?"
            params.append(status)
        if reason_code:
            query += " AND c.reason_code = ?"
            params.append(reason_code)
        if language:
            query += " AND c.language = ?"
            params.append(language)
        if brand:
            query += " AND LOWER(c.brand) LIKE ?"
            params.append(f"%{brand.lower()}%")
        query += " ORDER BY c.human_takeover DESC, urgency_score DESC, c.created_at DESC LIMIT 200"
        with self._lock:
            rows = self.conn.execute(query, params).fetchall()
        items = []
        for r in rows:
            d = dict(r)
            d.pop("tms_api_key_ref", None)
            items.append(d)
        return items

    def count_slot_bookings(self, pincode: str, date_str: str, slot: str) -> int:
        with self._lock:
            rows = self.conn.execute(
                """
                SELECT c.collected_json, n.payload_json
                FROM conversations c
                JOIN ndr_events n ON c.awb = n.awb
                WHERE c.state = 'RESOLVED' AND c.outcome_action = 'reattempt'
                """
            ).fetchall()
        count = 0
        for r in rows:
            try:
                out = ExtractedOutcome.model_validate_json(r["collected_json"])
                ndr = NDREvent.model_validate_json(r["payload_json"])
                eff_pin = out.pincode or ndr.address.pincode
                if eff_pin == pincode and out.date_str == date_str and out.slot and out.slot.value == slot:
                    count += 1
            except Exception:
                continue
        return count

    def get_dispatch_plan(self, pincode: Optional[str] = None, slot: Optional[str] = None) -> dict[str, Any]:
        """Group next-day rescued shipments by Pincode -> Slot -> Priority (P0/P1/P2) -> Landmark."""
        with self._lock:
            rows = self.conn.execute(
                """
                SELECT c.id AS conversation_id, c.awb, c.brand, c.outcome_action, c.collected_json, n.payload_json
                FROM conversations c
                JOIN ndr_events n ON c.awb = n.awb
                WHERE c.state = 'RESOLVED'
                  AND c.outcome_action IN ('reattempt', 'address_update', 'prepaid')
                """
            ).fetchall()

        slot_order = {"morning": 0, "afternoon": 1, "evening": 2, "unscheduled": 3}
        tier_order = {"P0": 0, "P1": 1, "P2": 2}
        items: list[dict[str, Any]] = []

        for r in rows:
            try:
                out = ExtractedOutcome.model_validate_json(r["collected_json"])
                ndr = NDREvent.model_validate_json(r["payload_json"])
            except Exception:
                continue
            eff_pin = (out.pincode or ndr.address.pincode or "").strip()
            eff_slot = out.slot.value if out.slot else "unscheduled"
            if pincode and pincode.strip() and eff_pin != pincode.strip():
                continue
            if slot and slot.strip() and eff_slot != slot.strip().lower():
                continue

            prio = compute_dispatch_priority(ndr, out)
            landmark = (out.landmark or ndr.address.landmark or "").strip()
            items.append(
                {
                    "conversation_id": r["conversation_id"],
                    "awb": ndr.awb,
                    "brand": ndr.brand,
                    "customer_name": ndr.customer.name,
                    "pincode": eff_pin or "UNKNOWN",
                    "city": out.city or ndr.address.city,
                    "address": out.line1 or ndr.address.line1,
                    "landmark": landmark,
                    "date": out.date_str or "Next Run",
                    "slot": eff_slot,
                    "action": r["outcome_action"],
                    "attempt_number": ndr.attempt_number,
                    "cod_amount": 0.0 if out.action == GoldAction.PREPAID else ndr.cod_amount,
                    "priority_tier": prio["tier"],
                    "priority_score": prio["score"],
                    "priority_reasons": prio["reasons"],
                    "dispatch_tag": format_dispatch_note(ndr, out),
                }
            )

        items.sort(
            key=lambda x: (
                x["pincode"],
                slot_order.get(x["slot"], 9),
                tier_order.get(x["priority_tier"], 9),
                -x["priority_score"],
                x["landmark"],
            )
        )

        pincodes = sorted({it["pincode"] for it in items})
        return {
            "summary": {
                "total_rescued": len(items),
                "p0_count": sum(1 for it in items if it["priority_tier"] == "P0"),
                "p1_count": sum(1 for it in items if it["priority_tier"] == "P1"),
                "p2_count": sum(1 for it in items if it["priority_tier"] == "P2"),
                "pincodes": pincodes,
            },
            "items": items,
        }

    def get_metrics(self) -> dict[str, Any]:
        total = self.conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]
        resolved = self.conn.execute(
            "SELECT COUNT(*) FROM conversations WHERE state IN ('RESOLVED', 'OPTED_OUT', 'CLOSED_POLITELY')"
        ).fetchone()[0]
        rescued = self.conn.execute(
            "SELECT COUNT(*) FROM conversations WHERE state = 'RESOLVED' AND outcome_action IN ('reattempt', 'address_update', 'prepaid')"
        ).fetchone()[0]
        cost_row = self.conn.execute("SELECT COALESCE(SUM(cost_inr), 0.0) FROM llm_usage_costs").fetchone()[0]

        ttr_rows = self.conn.execute(
            "SELECT created_at, resolved_at FROM conversations WHERE resolved_at IS NOT NULL"
        ).fetchall()
        ttrs: list[float] = []
        for r in ttr_rows:
            try:
                t1 = datetime.fromisoformat(r["created_at"].replace("Z", "+00:00"))
                t2 = datetime.fromisoformat(r["resolved_at"].replace("Z", "+00:00"))
                if t1.tzinfo is None:
                    t1 = t1.replace(tzinfo=timezone.utc)
                if t2.tzinfo is None:
                    t2 = t2.replace(tzinfo=timezone.utc)
                ttrs.append(max(0.1, (t2 - t1).total_seconds() / 60.0))
            except Exception:
                continue

        rescued_rows = self.conn.execute(
            """
            SELECT brand FROM conversations
            WHERE state = 'RESOLVED' AND outcome_action IN ('reattempt', 'address_update', 'prepaid')
            """
        ).fetchall()
        brand_cost_cache: dict[str, float] = {}
        rto_saved_inr = 0.0
        for rr in rescued_rows:
            b = rr["brand"]
            if b not in brand_cost_cache:
                brand_cost_cache[b] = self.get_brand_config(b).rto_freight_cost_inr
            rto_saved_inr += brand_cost_cache[b]
        rescued_pct = round((rescued / total) * 100.0, 1) if total else 0.0
        cost_per_rescue = round(cost_row / rescued, 2) if rescued else 0.0
        return {
            "contacted": total,
            "resolved": resolved,
            "rescued": rescued,
            "rescued_pct": rescued_pct,
            "median_ttr_minutes": round(statistics.median(ttrs), 2) if ttrs else 0.0,
            "rto_saved_inr": round(rto_saved_inr, 2),
            "total_cost_inr": round(float(cost_row), 2),
            "cost_per_rescue_inr": cost_per_rescue,
        }

    def get_brand_config(self, brand: str) -> BrandConfig:
        row = self.conn.execute("SELECT * FROM brand_configs WHERE brand = ?", (brand,)).fetchone()
        if not row:
            return BrandConfig(brand=brand)
        extra = json.loads(row["languages_json"])
        rto_cost = 175.0
        if isinstance(extra, dict):
            langs = extra.get("languages", ["en", "hi", "hinglish", "ta"])
            rto_cost = float(extra.get("rto_freight_cost_inr", 175.0))
        else:
            langs = extra
        return BrandConfig(
            brand=row["brand"],
            tone=row["tone"],
            rto_freight_cost_inr=rto_cost,
            allowed_actions=json.loads(row["allowed_actions_json"]),
            languages=langs,
        )

    def upsert_brand_config(self, cfg: BrandConfig) -> None:
        with self._lock:
            self.conn.execute(
                """
                INSERT INTO brand_configs (brand, tone, allowed_actions_json, languages_json)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(brand) DO UPDATE SET
                    tone=excluded.tone,
                    allowed_actions_json=excluded.allowed_actions_json,
                    languages_json=excluded.languages_json,
                    updated_at=datetime('now')
                """,
                (
                    cfg.brand,
                    cfg.tone,
                    json.dumps([a.value for a in cfg.allowed_actions]),
                    json.dumps(
                        {
                            "languages": [l.value for l in cfg.languages],
                            "rto_freight_cost_inr": cfg.rto_freight_cost_inr,
                        }
                    ),
                ),
            )
            self.conn.commit()
