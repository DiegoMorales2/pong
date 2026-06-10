"""
Pure-pandas technical indicator computation.
All functions accept a DataFrame with OHLCV columns and return float | None.
"""
import pandas as pd


def _safe(val) -> float | None:
    """Return None if value is NaN/None, else float."""
    if val is None:
        return None
    try:
        import math
        return None if math.isnan(float(val)) else float(val)
    except (TypeError, ValueError):
        return None


def compute_rsi(close: pd.Series, period: int = 14) -> float | None:
    if len(close) < period + 1:
        return None
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / period, adjust=False).mean()
    # Avoid division by zero: use RSI = 100*gain/(gain+loss) formula
    total = avg_gain + avg_loss
    rsi = 100 * avg_gain / total.replace(0, float("nan"))
    return _safe(rsi.iloc[-1])


def compute_macd(
    close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9
) -> tuple[float | None, float | None, float | None]:
    if len(close) < slow + signal:
        return None, None, None
    ema_fast = close.ewm(span=fast, adjust=False).mean()
    ema_slow = close.ewm(span=slow, adjust=False).mean()
    macd_line = ema_fast - ema_slow
    signal_line = macd_line.ewm(span=signal, adjust=False).mean()
    hist = macd_line - signal_line
    return _safe(macd_line.iloc[-1]), _safe(signal_line.iloc[-1]), _safe(hist.iloc[-1])


def compute_ema(close: pd.Series, period: int) -> float | None:
    if len(close) < period:
        return None
    return _safe(close.ewm(span=period, adjust=False).mean().iloc[-1])


def compute_bollinger(
    close: pd.Series, period: int = 20, std_dev: float = 2.0
) -> tuple[float | None, float | None, float | None]:
    if len(close) < period:
        return None, None, None
    mid = close.rolling(period).mean()
    std = close.rolling(period).std(ddof=0)
    upper = mid + std_dev * std
    lower = mid - std_dev * std
    return _safe(upper.iloc[-1]), _safe(mid.iloc[-1]), _safe(lower.iloc[-1])


def compute_atr(
    high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14
) -> float | None:
    if len(close) < period + 1:
        return None
    prev_close = close.shift(1)
    tr = pd.concat(
        [
            high - low,
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    atr = tr.ewm(alpha=1 / period, adjust=False).mean()
    return _safe(atr.iloc[-1])


def compute_vwap(
    high: pd.Series, low: pd.Series, close: pd.Series, volume: pd.Series
) -> float | None:
    if len(close) < 2:
        return None
    typical = (high + low + close) / 3
    vwap = (typical * volume).cumsum() / volume.cumsum()
    return _safe(vwap.iloc[-1])


def compute_all(df: pd.DataFrame) -> dict:
    """
    Compute all indicators from an OHLCV DataFrame.
    Expected columns: open, high, low, close, volume (lowercase).
    Returns a dict with all indicator values (None if insufficient data).
    """
    c, h, l, v = df["close"], df["high"], df["low"], df["volume"]

    macd_line, macd_signal, macd_hist = compute_macd(c)
    bb_upper, bb_mid, bb_lower = compute_bollinger(c)

    return {
        "rsi_14": compute_rsi(c),
        "macd_line": macd_line,
        "macd_signal": macd_signal,
        "macd_hist": macd_hist,
        "ema_9": compute_ema(c, 9),
        "ema_21": compute_ema(c, 21),
        "ema_50": compute_ema(c, 50),
        "bb_upper": bb_upper,
        "bb_mid": bb_mid,
        "bb_lower": bb_lower,
        "atr_14": compute_atr(h, l, c),
        "vwap": compute_vwap(h, l, c, v),
    }
