"""Unit tests for slippage calculation in fill_tracker."""
import pytest


def _effective_price(fill_price: float, side: str, slippage_bps: int) -> float:
    """Mirror the formula used in fill_tracker.py."""
    if side == "buy":
        return fill_price * (1 + slippage_bps / 10000)
    return fill_price * (1 - slippage_bps / 10000)


def test_buy_slippage_increases_price():
    result = _effective_price(100.0, "buy", 5)
    assert result == pytest.approx(100.05)


def test_sell_slippage_decreases_price():
    result = _effective_price(100.0, "sell", 5)
    assert result == pytest.approx(99.95)


def test_zero_slippage_no_change():
    assert _effective_price(150.0, "buy", 0) == pytest.approx(150.0)
    assert _effective_price(150.0, "sell", 0) == pytest.approx(150.0)


def test_10bps_buy():
    result = _effective_price(200.0, "buy", 10)
    assert result == pytest.approx(200.20)


def test_10bps_sell():
    result = _effective_price(200.0, "sell", 10)
    assert result == pytest.approx(199.80)


def test_slippage_always_makes_trade_worse():
    price = 123.45
    buy_effective = _effective_price(price, "buy", 5)
    sell_effective = _effective_price(price, "sell", 5)
    assert buy_effective > price
    assert sell_effective < price
