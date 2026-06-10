"""
Builds the prompt text sent to Claude for a single ticker decision.
"""
import json
from datetime import datetime, timezone

from backend.models import MarketSnapshot

SIGNAL_SYSTEM_PROMPT = """\
You are a disciplined quantitative trading analyst for a paper trading system.
You will receive a structured market context for a single equity ticker.
Your sole job is to evaluate the context and return a trading signal.

CRITICAL RULES:
1. Respond with ONLY a single JSON object. No markdown, no explanation outside the JSON.
2. The JSON MUST conform exactly to this schema:
   {"action": "buy"|"sell"|"hold", "ticker": "<string>", "confidence": <float 0.0-1.0>, "reasoning": "<string max 300 chars>"}
3. "action" must be exactly one of: "buy", "sell", "hold"
4. "confidence" must be a float between 0.0 and 1.0 inclusive
5. "reasoning" must be under 300 characters and reference specific data from the context
6. You cannot place orders. You are producing a recommendation only.
7. When uncertain, prefer "hold" with low confidence over a forced directional call.
8. Never recommend "sell" if the context shows no existing position — output "hold" instead.\
"""


def build_context(
    snapshot: MarketSnapshot,
    bar_history: list[dict],
    position_qty: float,
    position_avg_price: float | None,
    portfolio_value: float,
    cash_pct: float,
    trades_today: int,
    max_trades: int,
    circuit_breaker_active: bool,
    news_enabled: bool,
) -> str:
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # Serialize bar history (keep only key fields, round to 4dp)
    bars_payload = [
        {
            "t": str(b.get("timestamp", "")),
            "o": round(b.get("open", 0), 4),
            "h": round(b.get("high", 0), 4),
            "l": round(b.get("low", 0), 4),
            "c": round(b.get("close", 0), 4),
            "v": int(b.get("volume", 0)),
        }
        for b in bar_history
    ]

    indicators = {
        "rsi_14": snapshot.rsi_14,
        "macd_line": snapshot.macd_line,
        "macd_signal": snapshot.macd_signal,
        "macd_histogram": snapshot.macd_hist,
        "ema_9": snapshot.ema_9,
        "ema_21": snapshot.ema_21,
        "ema_50": snapshot.ema_50,
        "bb_upper": snapshot.bb_upper,
        "bb_mid": snapshot.bb_mid,
        "bb_lower": snapshot.bb_lower,
        "atr_14": snapshot.atr_14,
        "vwap": snapshot.vwap,
    }
    # Round all floats in indicators
    indicators = {
        k: round(v, 4) if isinstance(v, float) else v
        for k, v in indicators.items()
    }

    portfolio_ctx = {
        "current_position_qty": position_qty,
        "current_position_avg_price": position_avg_price,
        "portfolio_cash_pct": round(cash_pct, 4),
        "portfolio_total_value": round(portfolio_value, 2),
        "trades_executed_today": trades_today,
        "max_trades_per_day": max_trades,
    }

    market_status = "OPEN" if _is_market_hours() else "CLOSED"

    lines = [
        f"MARKET CONTEXT — {snapshot.ticker} — {timestamp}",
        "=" * 47,
        "PRICE DATA (15-min bars, last 10 bars):",
        json.dumps({"bars": bars_payload}, separators=(", ", ": ")),
        "",
        "TECHNICAL INDICATORS (computed on 15-min bars):",
        json.dumps(indicators, separators=(", ", ": ")),
        "",
        "PORTFOLIO CONTEXT:",
        json.dumps(portfolio_ctx, separators=(", ", ": ")),
        "",
    ]

    # News section
    if news_enabled and snapshot.news_headlines:
        try:
            headlines = json.loads(snapshot.news_headlines)
            lines.append("RECENT NEWS (last 24h, max 5 headlines):")
            lines.append(json.dumps(headlines, separators=(", ", ": ")))
        except Exception:
            lines.append("NEWS DATA: Not available this cycle.")
    else:
        lines.append("NEWS DATA: Not available this cycle.")

    lines += [
        "",
        "RISK CONSTRAINTS:",
        "- Max position size: 5% of portfolio",
        "- Long-only, no short selling",
        f"- Market hours only (currently: {market_status})",
        f"- Daily loss circuit breaker: {'ACTIVE — no new trades' if circuit_breaker_active else 'NOT ACTIVE'}",
        "",
        "Respond with ONLY the JSON signal object.",
    ]

    return "\n".join(lines)


def _is_market_hours() -> bool:
    import pytz
    now = datetime.now(pytz.timezone("America/New_York"))
    if now.weekday() >= 5:
        return False
    market_open = now.replace(hour=9, minute=30, second=0, microsecond=0)
    market_close = now.replace(hour=16, minute=0, second=0, microsecond=0)
    return market_open <= now < market_close
