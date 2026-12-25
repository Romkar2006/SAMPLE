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

from backend.contracts import BrandConfig, ConvState, ExtractedOutcome, Language, NDREvent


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

        rescued_pct = round((rescued / total) * 100.0, 1) if total else 0.0
        cost_per_rescue = round(cost_row / rescued, 2) if rescued else 0.0
        return {
            "contacted": total,
            "resolved": resolved,
            "rescued": rescued,
            "rescued_pct": rescued_pct,
            "median_ttr_minutes": round(statistics.median(ttrs), 2) if ttrs else 0.0,
            "rto_saved_inr": rescued * 175,
            "total_cost_inr": round(float(cost_row), 2),
            "cost_per_rescue_inr": cost_per_rescue,
        }

    def get_brand_config(self, brand: str) -> BrandConfig:
        row = self.conn.execute("SELECT * FROM brand_configs WHERE brand = ?", (brand,)).fetchone()
        if not row:
            return BrandConfig(brand=brand)
        return BrandConfig(
            brand=row["brand"],
            tone=row["tone"],
            allowed_actions=json.loads(row["allowed_actions_json"]),
            languages=json.loads(row["languages_json"]),
        )

    def upsert_brand_config(self, cfg: BrandConfig) -> None:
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
                json.dumps([l.value for l in cfg.languages]),
            ),
        )
        self.conn.commit()
