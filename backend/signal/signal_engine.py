"""
Signal engine: for each ticker's snapshot, build context → call Claude → write decision.
Runs tickers concurrently with a semaphore to throttle Claude API usage.
"""
import asyncio
import json
import logging
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from backend.config import settings
from backend.database import SessionLocal
from backend.models import Config, Decision, MarketSnapshot, PipelineRun, Position
from backend.signal.claude_client import call_claude
from backend.signal.context_builder import SIGNAL_SYSTEM_PROMPT, build_context

logger = logging.getLogger(__name__)

_semaphore: asyncio.Semaphore | None = None


def _get_semaphore() -> asyncio.Semaphore:
    global _semaphore
    if _semaphore is None:
        _semaphore = asyncio.Semaphore(settings.claude_max_concurrent)
    return _semaphore


async def _process_snapshot(
    snapshot: MarketSnapshot,
    cfg: Config,
    portfolio_value: float,
    cash_pct: float,
    trades_today: int,
    circuit_breaker_active: bool,
    pipeline_run_id: int,
) -> Decision:
    """Generate a Claude signal decision for one snapshot."""
    sem = _get_semaphore()

    # Retrieve position for this ticker
    with SessionLocal() as db:
        position = db.query(Position).filter(Position.ticker == snapshot.ticker).first()
        position_qty = float(position.qty) if position else 0.0
        position_avg = float(position.avg_entry_price) if position else None

    bar_history = snapshot.__dict__.get("_bar_history", [])

    user_msg = build_context(
        snapshot=snapshot,
        bar_history=bar_history,
        position_qty=position_qty,
        position_avg_price=position_avg,
        portfolio_value=portfolio_value,
        cash_pct=cash_pct,
        trades_today=trades_today,
        max_trades=cfg.max_trades_per_day,
        circuit_breaker_active=circuit_breaker_active,
        news_enabled=cfg.news_enabled,
    )

    decided_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    async with sem:
        signal, raw_response, parse_error, retry_attempted = await asyncio.to_thread(
            call_claude, SIGNAL_SYSTEM_PROMPT, user_msg
        )

    decision = Decision(
        pipeline_run_id=pipeline_run_id,
        snapshot_id=snapshot.id,
        decided_at=decided_at,
        ticker=snapshot.ticker,
        prompt_sent=user_msg,
        raw_response=raw_response,
        action=signal.action if signal else None,
        confidence=signal.confidence if signal else None,
        reasoning=signal.reasoning if signal else None,
        parse_error=parse_error,
        retry_attempted=retry_attempted,
    )

    logger.info(
        "Decision %s: action=%s confidence=%.2f parse_err=%s",
        snapshot.ticker,
        decision.action,
        decision.confidence or 0.0,
        decision.parse_error or "none",
    )
    return decision


async def run_signal_engine(pipeline_run: PipelineRun) -> list[Decision]:
    """
    Generate decisions for all snapshots in a pipeline run.
    Returns committed Decision objects.
    """
    with SessionLocal() as db:
        cfg = db.query(Config).first()
        snapshots = (
            db.query(MarketSnapshot)
            .filter(MarketSnapshot.pipeline_run_id == pipeline_run.id)
            .all()
        )
        # Detach from session so we can use in async context
        db.expunge_all()

    if not snapshots:
        logger.warning("No snapshots for pipeline run %d", pipeline_run.id)
        return []

    # Get portfolio state from Alpaca
    portfolio_value, cash_pct, trades_today = _get_portfolio_state()
    circuit_breaker_active = cfg.kill_switch_active if cfg else False

    tasks = [
        _process_snapshot(
            snapshot=s,
            cfg=cfg,
            portfolio_value=portfolio_value,
            cash_pct=cash_pct,
            trades_today=trades_today,
            circuit_breaker_active=circuit_breaker_active,
            pipeline_run_id=pipeline_run.id,
        )
        for s in snapshots
    ]

    decisions = await asyncio.gather(*tasks, return_exceptions=True)

    committed = []
    with SessionLocal() as db:
        for d in decisions:
            if isinstance(d, Exception):
                logger.error("Signal task failed: %s", d)
                continue
            db.add(d)
        db.commit()
        for d in decisions:
            if not isinstance(d, Exception):
                db.refresh(d)
                committed.append(d)

    return committed


def _get_portfolio_state() -> tuple[float, float, int]:
    """Return (portfolio_value, cash_pct, trades_today). Falls back to defaults."""
    try:
        from alpaca.trading.client import TradingClient
        client = TradingClient(
            api_key=settings.alpaca_paper_api_key,
            secret_key=settings.alpaca_paper_secret_key,
            paper=True,
        )
        account = client.get_account()
        portfolio_value = float(account.portfolio_value)
        cash = float(account.cash)
        cash_pct = cash / portfolio_value if portfolio_value > 0 else 1.0

        # Count today's trades from DB
        from backend.models import Order
        from datetime import date
        today = date.today().isoformat()
        with SessionLocal() as db:
            trades_today = (
                db.query(Order)
                .filter(
                    Order.submitted_at >= today,
                    Order.status.in_(["filled", "partially_filled"]),
                )
                .count()
            )

        return portfolio_value, cash_pct, trades_today

    except Exception as e:
        logger.warning("Could not fetch portfolio state: %s — using defaults", e)
        return 100000.0, 1.0, 0
