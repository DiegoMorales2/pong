"""
Claude-powered weekly retrospective analyst.
Produces structured JSON suggestions backed by specific evidence from the log.
"""
import json
import logging
from typing import Any

import anthropic
from pydantic import BaseModel, Field, field_validator

from backend.config import settings
from backend.database import SessionLocal
from backend.models import Decision, Fill, Order

logger = logging.getLogger(__name__)

ANALYST_SYSTEM_PROMPT = """\
You are a trading performance analyst reviewing a week of paper trading decisions.
Identify patterns — what worked, what failed, why — and produce evidence-backed suggestions.

CRITICAL RULES:
1. Respond ONLY with a JSON array of suggestion objects.
2. Schema: [{"suggestion": "<specific actionable change>", "evidence": "<cite specific
   decision IDs, dates, or statistics from the data>", "expected_effect": "<measurable
   outcome>", "priority": <1-5>}]
3. "evidence" MUST reference specific data points (e.g. "decision_id 142, 143 — both
   sold within 5 min of buy, both losses").
4. Maximum 5 suggestions. Priority 1 = most urgent.
5. You CANNOT suggest changes that apply automatically.
6. If fewer than 5 trades in the period, return [].
7. Never suggest a change you cannot support with evidence from the provided data.\
"""


class AnalystSuggestionItem(BaseModel):
    suggestion: str = Field(min_length=1)
    evidence: str = Field(min_length=10)
    expected_effect: str = Field(min_length=1)
    priority: int = Field(ge=1, le=5)

    @field_validator("evidence")
    @classmethod
    def evidence_must_be_specific(cls, v: str) -> str:
        # Reject vague evidence like "many trades" without specifics
        if len(v.split()) < 5:
            raise ValueError("evidence must be specific and reference actual data")
        return v


def build_analyst_context(stats: dict, decisions_sample: list[dict]) -> str:
    lines = [
        f"WEEKLY PERFORMANCE REPORT — Week of {stats['week_start']} to {stats['week_end']}",
        "=" * 65,
        "SUMMARY STATISTICS:",
        json.dumps(
            {k: v for k, v in stats.items() if k not in ("week_start", "week_end")},
            indent=2,
        ),
        "",
        f"DECISION SAMPLE (up to 20 decisions with outcomes):",
        json.dumps(decisions_sample, indent=2),
        "",
        "Respond with ONLY the JSON array of suggestions.",
    ]
    return "\n".join(lines)


def fetch_decisions_with_outcomes(week_start: str, week_end: str) -> list[dict]:
    """Fetch up to 20 recent decisions with their fill outcomes for the week."""
    with SessionLocal() as db:
        decisions = (
            db.query(Decision)
            .filter(
                Decision.decided_at >= week_start,
                Decision.action.in_(["buy", "sell"]),
                Decision.risk_approved == True,
            )
            .order_by(Decision.decided_at.desc())
            .limit(20)
            .all()
        )

        result = []
        for d in decisions:
            orders = db.query(Order).filter(Order.decision_id == d.id).all()
            fills = []
            for o in orders:
                fills += db.query(Fill).filter(Fill.order_id == o.id).all()

            outcome_pnl = None
            if fills:
                if d.action == "buy":
                    outcome_pnl = -(sum(f.fill_qty * f.effective_price for f in fills))
                else:
                    outcome_pnl = sum(f.fill_qty * f.effective_price for f in fills)

            result.append(
                {
                    "decision_id": d.id,
                    "ticker": d.ticker,
                    "decided_at": d.decided_at,
                    "action": d.action,
                    "confidence": d.confidence,
                    "reasoning": d.reasoning,
                    "risk_approved": d.risk_approved,
                    "outcome_pnl": round(outcome_pnl, 2) if outcome_pnl is not None else None,
                }
            )
    return result


def run_analyst(stats: dict) -> list[AnalystSuggestionItem]:
    """
    Call Claude with weekly stats and decision log. Return validated suggestions.
    """
    if stats.get("total_trades", 0) < 5:
        logger.info("Insufficient trades for analyst — skipping")
        return []

    decisions_sample = fetch_decisions_with_outcomes(stats["week_start"], stats["week_end"])
    user_msg = build_analyst_context(stats, decisions_sample)

    client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
    try:
        response = client.messages.create(
            model=settings.claude_model,
            max_tokens=1024,
            timeout=60.0,
            system=ANALYST_SYSTEM_PROMPT,
            messages=[{"role": "user", "content": user_msg}],
        )
        raw = response.content[0].text.strip()

        # Extract JSON array
        start = raw.find("[")
        end = raw.rfind("]")
        if start == -1 or end == -1:
            logger.error("Analyst: no JSON array in response")
            return []

        items = json.loads(raw[start : end + 1])
        suggestions = []
        for item in items[:5]:
            try:
                s = AnalystSuggestionItem(**item)
                suggestions.append(s)
            except Exception as e:
                logger.warning("Discarding suggestion with invalid schema: %s — %s", item, e)

        return suggestions

    except Exception as e:
        logger.error("Analyst Claude call failed: %s", e)
        return []
