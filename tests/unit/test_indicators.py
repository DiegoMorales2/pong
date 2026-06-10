"""Unit tests for pure-pandas indicator computation."""
import pandas as pd
import pytest

from backend.data.indicators import (
    compute_atr,
    compute_bollinger,
    compute_ema,
    compute_macd,
    compute_rsi,
    compute_vwap,
    compute_all,
)


def _series(values):
    return pd.Series(values, dtype=float)


def _ohlcv_df(n=30, seed=42):
    import random
    random.seed(seed)
    close = 100.0
    rows = []
    for _ in range(n):
        close += random.uniform(-2, 2)
        high = close + random.uniform(0, 1)
        low = close - random.uniform(0, 1)
        rows.append({"open": close, "high": high, "low": low, "close": close, "volume": 1000000})
    return pd.DataFrame(rows)


# ─── RSI ─────────────────────────────────────────────────────────────────────

def test_rsi_returns_float_with_sufficient_data():
    close = _series(list(range(1, 32)))  # 31 values
    result = compute_rsi(close)
    assert isinstance(result, float)
    assert 0 <= result <= 100


def test_rsi_returns_none_with_insufficient_data():
    close = _series([1, 2, 3])
    result = compute_rsi(close, period=14)
    assert result is None


def test_rsi_all_gains_near_100():
    close = _series([float(i) for i in range(1, 32)])  # monotonically increasing
    result = compute_rsi(close)
    assert result is not None
    assert result > 90  # strong uptrend → high RSI


def test_rsi_all_losses_near_0():
    close = _series([float(31 - i) for i in range(31)])  # monotonically decreasing
    result = compute_rsi(close)
    assert result is not None
    assert result < 10


# ─── MACD ────────────────────────────────────────────────────────────────────

def test_macd_returns_three_values():
    close = _series([float(i) for i in range(50)])
    line, signal, hist = compute_macd(close)
    assert isinstance(line, float)
    assert isinstance(signal, float)
    assert isinstance(hist, float)


def test_macd_insufficient_data_returns_none():
    close = _series([1.0, 2.0, 3.0])
    line, signal, hist = compute_macd(close)
    assert line is None and signal is None and hist is None


def test_macd_histogram_is_line_minus_signal():
    close = _series([float(i) + (i % 3) * 0.5 for i in range(50)])
    line, signal, hist = compute_macd(close)
    if line is not None and signal is not None and hist is not None:
        assert abs(hist - (line - signal)) < 1e-9


# ─── EMA ─────────────────────────────────────────────────────────────────────

def test_ema_returns_float():
    close = _series([float(i) for i in range(1, 30)])
    assert isinstance(compute_ema(close, 9), float)
    assert isinstance(compute_ema(close, 21), float)


def test_ema_insufficient_data_returns_none():
    close = _series([1.0, 2.0])
    assert compute_ema(close, 9) is None


def test_ema_single_value_returns_that_value():
    close = _series([42.0] * 20)
    result = compute_ema(close, 9)
    assert result == pytest.approx(42.0, abs=0.01)


# ─── Bollinger Bands ─────────────────────────────────────────────────────────

def test_bollinger_returns_three_values():
    close = _series([float(i) for i in range(30)])
    upper, mid, lower = compute_bollinger(close)
    assert upper is not None and mid is not None and lower is not None


def test_bollinger_upper_gt_mid_gt_lower():
    close = _series([float(i) + (i % 5) for i in range(30)])
    upper, mid, lower = compute_bollinger(close)
    assert upper > mid > lower


def test_bollinger_insufficient_data():
    close = _series([1.0] * 10)
    upper, mid, lower = compute_bollinger(close, period=20)
    assert upper is None and mid is None and lower is None


# ─── ATR ─────────────────────────────────────────────────────────────────────

def test_atr_returns_positive_float():
    df = _ohlcv_df(30)
    result = compute_atr(df["high"], df["low"], df["close"])
    assert isinstance(result, float)
    assert result > 0


def test_atr_insufficient_data_returns_none():
    df = _ohlcv_df(5)
    result = compute_atr(df["high"], df["low"], df["close"], period=14)
    assert result is None


# ─── VWAP ────────────────────────────────────────────────────────────────────

def test_vwap_returns_float():
    df = _ohlcv_df(20)
    result = compute_vwap(df["high"], df["low"], df["close"], df["volume"])
    assert isinstance(result, float)
    assert result > 0


def test_vwap_near_price_range():
    df = _ohlcv_df(20)
    result = compute_vwap(df["high"], df["low"], df["close"], df["volume"])
    assert df["low"].min() <= result <= df["high"].max()


# ─── compute_all ─────────────────────────────────────────────────────────────

def test_compute_all_returns_all_keys():
    df = _ohlcv_df(60)
    result = compute_all(df)
    expected_keys = {
        "rsi_14", "macd_line", "macd_signal", "macd_hist",
        "ema_9", "ema_21", "ema_50",
        "bb_upper", "bb_mid", "bb_lower",
        "atr_14", "vwap",
    }
    assert set(result.keys()) == expected_keys


def test_compute_all_with_sufficient_data_no_nones():
    df = _ohlcv_df(60)
    result = compute_all(df)
    # With 60 bars all indicators should be computable
    for k, v in result.items():
        assert v is not None, f"Expected non-None for {k}"


def test_compute_all_with_insufficient_data_returns_nones():
    df = _ohlcv_df(5)
    result = compute_all(df)
    # With only 5 bars, most indicators should be None
    assert result["rsi_14"] is None
    assert result["ema_50"] is None
