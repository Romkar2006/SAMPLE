"""300-conversation automated evaluation harness (G1): outcome accuracy & INR cost/rescue."""

from __future__ import annotations

import asyncio
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

_REPO_ROOT = str(Path(__file__).resolve().parent.parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from backend.agent.date_parser import IST
from backend.agent.orchestrator import NDROrchestrator
from backend.contracts import ConvState, ExtractedOutcome, GoldAction, Language, NDREvent, ReasonCode


async def _mock_pincode_checker(pin: str) -> bool:
    return len(pin) == 6 and pin.isdigit()


async def run_eval(dataset_path: str = "sample_conversations.jsonl") -> dict:
    orchestrator = NDROrchestrator(pincode_checker=_mock_pincode_checker)
    rows = [json.loads(line) for line in Path(dataset_path).read_text(encoding="utf-8").splitlines() if line.strip()]

    passed = 0
    total_cost = 0.0
    rescued = 0
    by_action = Counter()
    passed_by_action = Counter()
    failures: list[dict] = []

    for row in rows:
        gold = row["gold"]
        expected_action = gold["action"]
        by_action[expected_action] += 1

        lang_raw = row.get("language") or "en"
        ndr = NDREvent(
            awb=f"EVAL_{row['conversation_id']}",
            brand=row.get("brand", "Wakefit"),
            reason_code=ReasonCode(row["reason_code"]),
            customer={"name": "Customer", "phone": "9876543210", "language": Language(lang_raw)},
            address={"line1": "Old Address", "city": row.get("city", "Bengaluru"), "pincode": "560001"},
        )

        turn0 = await orchestrator.start_conversation(ndr)
        state = turn0.state
        collected = turn0.extracted or ExtractedOutcome()
        last_action = None

        turns = row.get("customer_turns") or []
        if not turns:
            r1 = await orchestrator.handle_no_reply_timeout(ndr, state)
            r2 = await orchestrator.handle_no_reply_timeout(ndr, r1.state)
            if r1.state == ConvState.REMINDER_SENT and r2.state == ConvState.HANDED_TO_OPS:
                last_action = GoldAction.NO_REPLY.value
        else:
            for idx, msg in enumerate(turns, start=1):
                res = await orchestrator.handle_turn(
                    ndr=ndr,
                    state=state,
                    collected=collected,
                    history=[],
                    user_text=msg,
                    turn_count=idx,
                    now_ist=datetime(2026, 12, 21, 10, 0, tzinfo=IST),
                )
                state = res.state
                collected = res.extracted or collected
                total_cost += res.cost_inr
                if collected.action:
                    last_action = collected.action.value

        ok = last_action == expected_action
        if ok and expected_action == "reattempt":
            if gold.get("day_offset") is not None and collected.day_offset != gold["day_offset"]:
                ok = False
            if gold.get("slot") and (not collected.slot or collected.slot.value != gold["slot"]):
                ok = False
        if ok and expected_action == "address_update":
            if gold.get("pincode") and collected.pincode != gold["pincode"]:
                ok = False

        if ok:
            passed += 1
            passed_by_action[expected_action] += 1
            if expected_action in ("reattempt", "address_update", "prepaid"):
                rescued += 1
        else:
            failures.append(
                {
                    "id": row["conversation_id"],
                    "expected": expected_action,
                    "got": last_action,
                    "gold": gold,
                    "collected": collected.model_dump(exclude_none=True),
                }
            )

    accuracy = round((passed / len(rows)) * 100, 2) if rows else 0.0
    cost_per_rescue = round(total_cost / rescued, 4) if rescued else 0.0
    report = {
        "total": len(rows),
        "passed": passed,
        "accuracy_pct": accuracy,
        "rescued": rescued,
        "total_cost_inr": round(total_cost, 4),
        "cost_per_rescue_inr": cost_per_rescue,
        "by_action": {k: f"{passed_by_action[k]}/{by_action[k]}" for k in sorted(by_action)},
        "sample_failures": failures[:10],
    }
    return report


if __name__ == "__main__":
    summary = asyncio.run(run_eval())
    print(json.dumps(summary, indent=2, ensure_ascii=False))
