"""
Risk rule functions — pure Python, no DB/ORM dependencies.
Every function returns a RuleResult(ok, rejection_code).
"""
from dataclasses import dataclass
from datetime import datetime

import pytz

ET = pytz.timezone("America/New_York")

MARKET_OPEN_HOUR = 9
MARKET_OPEN_MINUTE = 30
MARKET_CLOSE_HOUR = 16
MARKET_CLOSE_MINUTE = 0


@dataclass(frozen=True)
class RuleResult:
    ok: bool
    rejection_code: str | None = None


def check_kill_switch(active: bool) -> RuleResult:
    if active:
        return RuleResult(False, "KILL_SWITCH_ACTIVE")
    return RuleResult(True)


def check_circuit_breaker(active: bool) -> RuleResult:
    if active:
        return RuleResult(False, "CIRCUIT_BREAKER_ACTIVE")
    return RuleResult(True)


def check_market_hours(timestamp_utc: datetime) -> RuleResult:
    """
    Returns ok=True only if timestamp falls within NYSE market hours (9:30–16:00 ET, Mon–Fri).
    """
    et_time = timestamp_utc.astimezone(ET)
    if et_time.weekday() >= 5:  # Saturday=5, Sunday=6
        return RuleResult(False, "MARKET_CLOSED_WEEKEND")
    open_time = et_time.replace(
        hour=MARKET_OPEN_HOUR, minute=MARKET_OPEN_MINUTE, second=0, microsecond=0
    )
    close_time = et_time.replace(
        hour=MARKET_CLOSE_HOUR, minute=MARKET_CLOSE_MINUTE, second=0, microsecond=0
    )
    if not (open_time <= et_time < close_time):
        return RuleResult(False, "MARKET_CLOSED")
    return RuleResult(True)


def check_ticker_whitelist(ticker: str, whitelist: list[str]) -> RuleResult:
    if ticker.upper() not in [t.upper() for t in whitelist]:
        return RuleResult(False, "TICKER_NOT_WHITELISTED")
    return RuleResult(True)


def check_long_only(side: str) -> RuleResult:
    if side.lower() != "buy" and side.lower() != "sell":
        return RuleResult(False, "INVALID_SIDE")
    return RuleResult(True)


def check_position_size(
    proposed_value: float, portfolio_value: float, max_pct: float
) -> tuple[RuleResult, float]:
    """
    Returns (result, approved_value).
    If proposed_value exceeds max_pct * portfolio_value, it is resized (not rejected).
    Returns approved_value = min(proposed_value, max_allowed).
    """
    if portfolio_value <= 0:
        return RuleResult(False, "INVALID_PORTFOLIO_VALUE"), 0.0
    max_allowed = portfolio_value * max_pct
    approved_value = min(proposed_value, max_allowed)
    return RuleResult(True), approved_value


def check_sufficient_cash(order_value: float, cash_balance: float) -> RuleResult:
    if order_value > cash_balance:
        return RuleResult(False, "INSUFFICIENT_CASH")
    return RuleResult(True)


def check_daily_trade_count(trades_today: int, max_trades: int) -> RuleResult:
    if trades_today >= max_trades:
        return RuleResult(False, "MAX_TRADES_PER_DAY_REACHED")
    return RuleResult(True)


def check_sell_has_position(side: str, position_qty: float) -> RuleResult:
    if side.lower() == "sell" and (position_qty is None or position_qty <= 0):
        return RuleResult(False, "NO_POSITION_TO_SELL")
    return RuleResult(True)
