"""
Exhaustive unit tests for backend/risk/rules.py.
All tests are pure: no DB, no network, no side effects.
"""
import pytest
from datetime import datetime, timezone
import pytz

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

ET = pytz.timezone("America/New_York")
WHITELIST = ["SPY", "QQQ", "AAPL", "MSFT", "GOOGL", "AMZN", "NVDA"]


# ─── Helpers ────────────────────────────────────────────────────────────────

def et_time(year, month, day, hour, minute, weekday_override=None):
    """Create a UTC datetime corresponding to a given ET time on a weekday."""
    naive = datetime(year, month, day, hour, minute, 0)
    local = ET.localize(naive)
    return local.astimezone(pytz.utc)


# Monday 2025-01-13 is a market day
MON = (2025, 1, 13)
SAT = (2025, 1, 11)
SUN = (2025, 1, 12)


# ─── Kill switch ─────────────────────────────────────────────────────────────

def test_kill_switch_active_rejects():
    r = check_kill_switch(active=True)
    assert r.ok is False
    assert r.rejection_code == "KILL_SWITCH_ACTIVE"


def test_kill_switch_inactive_passes():
    r = check_kill_switch(active=False)
    assert r.ok is True
    assert r.rejection_code is None


# ─── Circuit breaker ─────────────────────────────────────────────────────────

def test_circuit_breaker_active_rejects():
    r = check_circuit_breaker(active=True)
    assert r.ok is False
    assert r.rejection_code == "CIRCUIT_BREAKER_ACTIVE"


def test_circuit_breaker_inactive_passes():
    r = check_circuit_breaker(active=False)
    assert r.ok is True


# ─── Market hours ────────────────────────────────────────────────────────────

def test_market_closed_before_open():
    ts = et_time(*MON, 9, 25)  # 09:25 ET — before open
    r = check_market_hours(ts)
    assert r.ok is False
    assert r.rejection_code == "MARKET_CLOSED"


def test_market_open_at_930():
    ts = et_time(*MON, 9, 30)  # exactly at open
    r = check_market_hours(ts)
    assert r.ok is True


def test_market_open_mid_day():
    ts = et_time(*MON, 10, 30)
    r = check_market_hours(ts)
    assert r.ok is True


def test_market_open_at_1559():
    ts = et_time(*MON, 15, 59)  # last minute
    r = check_market_hours(ts)
    assert r.ok is True


def test_market_closed_at_1600():
    ts = et_time(*MON, 16, 0)  # exactly at close
    r = check_market_hours(ts)
    assert r.ok is False
    assert r.rejection_code == "MARKET_CLOSED"


def test_market_closed_after_close():
    ts = et_time(*MON, 17, 0)
    r = check_market_hours(ts)
    assert r.ok is False


def test_market_closed_saturday():
    ts = et_time(*SAT, 10, 0)
    r = check_market_hours(ts)
    assert r.ok is False
    assert r.rejection_code == "MARKET_CLOSED_WEEKEND"


def test_market_closed_sunday():
    ts = et_time(*SUN, 12, 0)
    r = check_market_hours(ts)
    assert r.ok is False
    assert r.rejection_code == "MARKET_CLOSED_WEEKEND"


# ─── Ticker whitelist ─────────────────────────────────────────────────────────

def test_ticker_in_whitelist():
    for t in WHITELIST:
        r = check_ticker_whitelist(t, WHITELIST)
        assert r.ok is True


def test_ticker_not_in_whitelist():
    r = check_ticker_whitelist("TSLA", WHITELIST)
    assert r.ok is False
    assert r.rejection_code == "TICKER_NOT_WHITELISTED"


def test_ticker_case_insensitive():
    r = check_ticker_whitelist("aapl", WHITELIST)
    assert r.ok is True


def test_ticker_empty_whitelist():
    r = check_ticker_whitelist("SPY", [])
    assert r.ok is False


# ─── Long only ───────────────────────────────────────────────────────────────

def test_buy_side_allowed():
    r = check_long_only("buy")
    assert r.ok is True


def test_sell_side_allowed():
    r = check_long_only("sell")
    assert r.ok is True


def test_invalid_side_rejected():
    r = check_long_only("short")
    assert r.ok is False


# ─── Position sizing ─────────────────────────────────────────────────────────

def test_position_exactly_at_max_approved():
    result, approved_value = check_position_size(5000.0, 100000.0, 0.05)
    assert result.ok is True
    assert approved_value == 5000.0


def test_position_below_max_approved():
    result, approved_value = check_position_size(4000.0, 100000.0, 0.05)
    assert result.ok is True
    assert approved_value == 4000.0


def test_position_above_max_resized():
    # Proposed $6000, max 5% of $100k = $5000 → resized to $5000
    result, approved_value = check_position_size(6000.0, 100000.0, 0.05)
    assert result.ok is True
    assert approved_value == 5000.0


def test_position_resize_uses_max():
    result, approved_value = check_position_size(10000.0, 100000.0, 0.05)
    assert result.ok is True
    assert approved_value == pytest.approx(5000.0)


def test_invalid_portfolio_value_rejected():
    result, _ = check_position_size(1000.0, 0.0, 0.05)
    assert result.ok is False
    assert result.rejection_code == "INVALID_PORTFOLIO_VALUE"


# ─── Sufficient cash ─────────────────────────────────────────────────────────

def test_order_within_cash_approved():
    r = check_sufficient_cash(4999.0, 5000.0)
    assert r.ok is True


def test_order_exactly_cash_approved():
    r = check_sufficient_cash(5000.0, 5000.0)
    assert r.ok is True


def test_order_exceeds_cash_rejected():
    r = check_sufficient_cash(5001.0, 5000.0)
    assert r.ok is False
    assert r.rejection_code == "INSUFFICIENT_CASH"


# ─── Daily trade count ───────────────────────────────────────────────────────

def test_zero_trades_approved():
    r = check_daily_trade_count(0, 3)
    assert r.ok is True


def test_two_trades_approved():
    r = check_daily_trade_count(2, 3)
    assert r.ok is True


def test_at_limit_rejected():
    r = check_daily_trade_count(3, 3)
    assert r.ok is False
    assert r.rejection_code == "MAX_TRADES_PER_DAY_REACHED"


def test_above_limit_rejected():
    r = check_daily_trade_count(5, 3)
    assert r.ok is False


# ─── Sell requires position ──────────────────────────────────────────────────

def test_sell_with_position_approved():
    r = check_sell_has_position("sell", 10.0)
    assert r.ok is True


def test_sell_zero_position_rejected():
    r = check_sell_has_position("sell", 0.0)
    assert r.ok is False
    assert r.rejection_code == "NO_POSITION_TO_SELL"


def test_sell_none_position_rejected():
    r = check_sell_has_position("sell", None)
    assert r.ok is False


def test_buy_without_position_approved():
    # Buy doesn't require an existing position
    r = check_sell_has_position("buy", 0.0)
    assert r.ok is True


def test_buy_with_position_approved():
    r = check_sell_has_position("buy", 10.0)
    assert r.ok is True
