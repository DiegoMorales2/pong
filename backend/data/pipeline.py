"""
Data pipeline orchestrator: fetch OHLCV + indicators + news for all tickers,
write pipeline_run and market_snapshot rows.
"""
import json
import logging
import time
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from backend.config import settings
from backend.data.indicators import compute_all
from backend.data.market_data import fetch_15min_bars
from backend.data.news import fetch_news
from backend.database import SessionLocal
from backend.models import MarketSnapshot, PipelineRun

logger = logging.getLogger(__name__)

TICKERS = ["SPY", "QQQ", "AAPL", "MSFT", "GOOGL", "AMZN", "NVDA"]


def _process_ticker(ticker: str, db: Session) -> tuple[MarketSnapshot | None, bool, bool]:
    """
    Fetch data for one ticker. Returns (snapshot, data_ok, news_ok).
    """
    # Fetch 15-min bars (used for indicators and the signal prompt)
    bars = fetch_15min_bars(ticker)
    if bars.empty or len(bars) < 2:
        logger.warning("No bars for %s", ticker)
        return None, False, True

    # Compute indicators on the 15-min series
    indicators = compute_all(bars)

    # Latest bar metadata
    last_bar = bars.iloc[-1]
    bar_time = last_bar["timestamp"]
    if hasattr(bar_time, "isoformat"):
        bar_time_str = bar_time.isoformat()
    else:
        bar_time_str = str(bar_time)

    # Fetch news (optional — degrades gracefully)
    headlines, news_ok = fetch_news(ticker) if settings.news_enabled else ([], True)

    snapshot = MarketSnapshot(
        pipeline_run_id=0,  # filled in by caller
        ticker=ticker,
        bar_time=bar_time_str,
        open=float(last_bar["open"]),
        high=float(last_bar["high"]),
        low=float(last_bar["low"]),
        close=float(last_bar["close"]),
        volume=int(last_bar["volume"]),
        news_headlines=json.dumps(headlines) if headlines else None,
        # Store the last 10 bars as JSON for the signal prompt
        **{k: v for k, v in indicators.items()},
    )
    # Attach serialized bar history for the signal context builder
    snapshot.__dict__["_bar_history"] = bars.tail(10).to_dict(orient="records")

    return snapshot, True, news_ok


def run_pipeline() -> PipelineRun:
    """
    Run the full data pipeline for all configured tickers.
    Returns the PipelineRun ORM object (committed to DB).
    """
    start_ms = int(time.time() * 1000)
    run_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    with SessionLocal() as db:
        run = PipelineRun(
            run_at=run_at,
            tickers_ok="[]",
            tickers_failed="[]",
        )
        db.add(run)
        db.flush()  # get run.id

        tickers_ok = []
        tickers_failed = []
        all_news_ok = True

        tickers = _get_whitelist(db)

        for ticker in tickers:
            try:
                snapshot, data_ok, news_ok = _process_ticker(ticker, db)
                if not news_ok:
                    all_news_ok = False
                if data_ok and snapshot is not None:
                    snapshot.pipeline_run_id = run.id
                    db.add(snapshot)
                    tickers_ok.append(ticker)
                else:
                    tickers_failed.append(ticker)
            except Exception as e:
                logger.error("Pipeline error for %s: %s", ticker, e)
                tickers_failed.append(ticker)

        run.tickers_ok = json.dumps(tickers_ok)
        run.tickers_failed = json.dumps(tickers_failed)
        run.news_ok = all_news_ok
        run.indicators_ok = len(tickers_ok) > 0
        run.duration_ms = int(time.time() * 1000) - start_ms

        if len(tickers_failed) > len(tickers) / 2:
            run.error_detail = f"Majority of tickers failed: {tickers_failed}"
            logger.error("Pipeline: majority of tickers failed — %s", tickers_failed)

        db.commit()
        db.refresh(run)

    logger.info(
        "Pipeline run %d: %d ok, %d failed in %dms",
        run.id,
        len(tickers_ok),
        len(tickers_failed),
        run.duration_ms or 0,
    )
    return run


def _get_whitelist(db: Session) -> list[str]:
    from backend.models import Config
    cfg = db.query(Config).first()
    if cfg and cfg.ticker_whitelist:
        try:
            return json.loads(cfg.ticker_whitelist)
        except Exception:
            pass
    return TICKERS
