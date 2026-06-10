"""
Fetch OHLCV bars from Alpaca. Incremental: only fetches bars newer than last known bar.
"""
import logging
from datetime import datetime, timedelta, timezone

import pandas as pd
from alpaca.data.historical import StockHistoricalDataClient
from alpaca.data.requests import StockBarsRequest
from alpaca.data.timeframe import TimeFrame

from backend.config import settings

logger = logging.getLogger(__name__)

_client: StockHistoricalDataClient | None = None


def _get_client() -> StockHistoricalDataClient:
    global _client
    if _client is None:
        _client = StockHistoricalDataClient(
            api_key=settings.alpaca_paper_api_key,
            secret_key=settings.alpaca_paper_secret_key,
        )
    return _client


def fetch_bars(
    ticker: str,
    timeframe: TimeFrame,
    limit: int,
    start: datetime | None = None,
) -> pd.DataFrame:
    """
    Fetch up to `limit` bars for `ticker`. Returns DataFrame with lowercase
    columns: timestamp, open, high, low, close, volume. Empty on failure.
    """
    client = _get_client()

    if start is None:
        # Default lookback
        if timeframe == TimeFrame.Day:
            start = datetime.now(timezone.utc) - timedelta(days=limit + 10)
        else:
            start = datetime.now(timezone.utc) - timedelta(minutes=limit * 15 + 60)

    req = StockBarsRequest(
        symbol_or_symbols=ticker,
        timeframe=timeframe,
        start=start,
        limit=limit,
    )
    try:
        bars = client.get_stock_bars(req)
        df = bars.df
        if df.empty:
            return pd.DataFrame()

        # Flatten multi-index if present
        if isinstance(df.index, pd.MultiIndex):
            df = df.xs(ticker, level="symbol")

        df = df.reset_index()
        df.columns = [c.lower() for c in df.columns]

        # Ensure standard column names
        if "timestamp" not in df.columns and df.columns[0] != "timestamp":
            df = df.rename(columns={df.columns[0]: "timestamp"})

        return df[["timestamp", "open", "high", "low", "close", "volume"]].copy()

    except Exception as e:
        logger.warning("fetch_bars failed for %s: %s", ticker, e)
        return pd.DataFrame()


def fetch_15min_bars(ticker: str, last_bar_time: datetime | None = None) -> pd.DataFrame:
    start = last_bar_time if last_bar_time else None
    return fetch_bars(ticker, TimeFrame.Minute, limit=200, start=start)


def fetch_daily_bars(ticker: str, last_bar_time: datetime | None = None) -> pd.DataFrame:
    start = last_bar_time if last_bar_time else None
    return fetch_bars(ticker, TimeFrame.Day, limit=60, start=start)
