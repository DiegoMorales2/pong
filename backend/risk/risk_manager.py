"""
Risk manager: fetches current state from DB, applies all rules, returns RiskDecision.
"""
import json
import logging
from dataclasses import dataclass
from datetime import date, datetime, timezone

from sqlalchemy.orm import Session

from backend.models import Config, Order, Position
from backend.risk import circuit_breaker
from backend.risk.rules import (
    RuleResult,
    check_circuit_breaker,
    check_daily_trade_count,
    check_kill_switch,
    check_long_only,
    check_market_hours,
    check_position_size,
    check_sell_has_position,
    check_sufficient_cash,
    check_ticker_whitelist,
)

logger = logging.getLogger(__name__)


@dataclass
class RiskDecision:
    approved: bool
    rejection_code: str | None
    original_qty: float
    approved_qty: float
    approved_value: float


def evaluate(
    db: Session,
    ticker: str,
    side: str,           # "buy" or "sell"
    action: str,         # "buy", "sell", or "hold"
    price: float,        # current market price
    portfolio_value: float,
    cash_balance: float,
    now_utc: datetime | None = None,
) -> RiskDecision:
    """
    Run all risk checks for a proposed trade. Returns RiskDecision.
    Holds are always approved (they never reach execution).
    """
    if action == "hold":
        return RiskDecision(
            approved=True,
            rejection_code=None,
            original_qty=0.0,
            approved_qty=0.0,
            approved_value=0.0,
        )

    if now_utc is None:
        now_utc = datetime.now(timezone.utc)

    cfg = db.query(Config).first()
    if not cfg:
        return _reject("NO_CONFIG", 0.0)

    whitelist = json.loads(cfg.ticker_whitelist) if cfg.ticker_whitelist else []
    max_pct = cfg.max_position_pct
    max_trades = cfg.max_trades_per_day

    # --- Kill switch ---
    r = check_kill_switch(cfg.kill_switch_active)
    if not r.ok:
        return _reject(r.rejection_code, 0.0)

    # --- Circuit breaker ---
    cb_active = circuit_breaker.check_and_update(db)
    r = check_circuit_breaker(cb_active)
    if not r.ok:
        return _reject(r.rejection_code, 0.0)

    # --- Market hours ---
    r = check_market_hours(now_utc)
    if not r.ok:
        return _reject(r.rejection_code, 0.0)

    # --- Ticker whitelist ---
    r = check_ticker_whitelist(ticker, whitelist)
    if not r.ok:
        return _reject(r.rejection_code, 0.0)

    # --- Long only ---
    r = check_long_only(side)
    if not r.ok:
        return _reject(r.rejection_code, 0.0)

    # --- Sell requires existing position ---
    position = db.query(Position).filter(Position.ticker == ticker).first()
    position_qty = float(position.qty) if position else 0.0
    r = check_sell_has_position(side, position_qty)
    if not r.ok:
        return _reject(r.rejection_code, 0.0)

    # --- Daily trade count ---
    today = date.today().isoformat()
    trades_today = (
        db.query(Order)
        .filter(
            Order.submitted_at >= today,
            Order.status.in_(["filled", "partially_filled"]),
        )
        .count()
    )
    r = check_daily_trade_count(trades_today, max_trades)
    if not r.ok:
        return _reject(r.rejection_code, 0.0)

    # --- Position sizing (resize, not reject) ---
    if side == "buy":
        proposed_value = portfolio_value * max_pct  # target full position
        _, approved_value = check_position_size(proposed_value, portfolio_value, max_pct)

        r = check_sufficient_cash(approved_value, cash_balance)
        if not r.ok:
            # Try to use whatever cash is available (if meaningful)
            if cash_balance >= price:
                approved_value = cash_balance
            else:
                return _reject(r.rejection_code, 0.0)

        approved_qty = approved_value / price if price > 0 else 0.0
        original_qty = proposed_value / price if price > 0 else 0.0
    else:
        # Sell: sell entire position
        approved_qty = position_qty
        original_qty = position_qty
        approved_value = approved_qty * price

    if approved_qty <= 0:
        return _reject("ZERO_QTY", 0.0)

    return RiskDecision(
        approved=True,
        rejection_code=None,
        original_qty=round(original_qty, 6),
        approved_qty=round(approved_qty, 6),
        approved_value=round(approved_value, 2),
    )


def _reject(code: str | None, qty: float) -> RiskDecision:
    logger.info("Risk rejected: %s", code)
    return RiskDecision(
        approved=False,
        rejection_code=code,
        original_qty=qty,
        approved_qty=0.0,
        approved_value=0.0,
    )
