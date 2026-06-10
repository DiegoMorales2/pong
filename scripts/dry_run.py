"""
Run one full decision cycle in DRY_RUN mode for a specific ticker or all tickers.
Usage: python scripts/dry_run.py [--ticker AAPL]
"""
import argparse
import asyncio
import json
import logging
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

# Force dry run mode
os.environ["DRY_RUN"] = "true"

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("dry_run")


async def main(ticker: str | None = None) -> None:
    from backend.database import Base, engine, SessionLocal
    from backend.models import Config
    from backend.data.pipeline import run_pipeline
    from backend.signal.signal_engine import run_signal_engine

    # Ensure DB exists
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        if not db.query(Config).first():
            db.add(Config())
            db.commit()

    logger.info("=== DRY RUN START ===")
    logger.info("Running data pipeline...")
    pipeline_run = await asyncio.to_thread(run_pipeline)
    logger.info("Pipeline run %d: tickers_ok=%s", pipeline_run.id, pipeline_run.tickers_ok)

    logger.info("Running signal engine...")
    decisions = await run_signal_engine(pipeline_run)

    logger.info("\n=== DECISIONS ===")
    for d in decisions:
        if ticker and d.ticker != ticker.upper():
            continue
        logger.info(
            "%s: action=%s confidence=%s risk_approved=%s parse_err=%s",
            d.ticker,
            d.action,
            d.confidence,
            d.risk_approved,
            d.parse_error or "none",
        )

    logger.info("\n=== DRY RUN COMPLETE ===")
    logger.info("Decisions written to DB. No orders submitted.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--ticker", default=None, help="Filter to specific ticker")
    args = parser.parse_args()
    asyncio.run(main(args.ticker))
