"""
APScheduler configuration. All jobs are async coroutines on AsyncIOScheduler.
The scheduler is started/stopped in backend/main.py lifespan.
"""
import asyncio
import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

logger = logging.getLogger(__name__)

scheduler = AsyncIOScheduler(timezone="America/New_York")


async def decision_cycle_job() -> None:
    """Run one full decision cycle: pipeline → signals → risk → execution."""
    logger.info("Decision cycle starting")
    try:
        from backend.data.pipeline import run_pipeline
        from backend.signal.signal_engine import run_signal_engine
        from backend.execution.order_manager import submit_order
        from backend.execution.fill_tracker import track_fill
        from backend.risk.risk_manager import evaluate
        from backend.database import SessionLocal
        from backend.models import Config, Position
        import asyncio

        pipeline_run = await asyncio.to_thread(run_pipeline)
        decisions = await run_signal_engine(pipeline_run)

        with SessionLocal() as db:
            cfg = db.query(Config).first()
            if not cfg or not cfg.auto_trade_enabled:
                logger.info("Auto-trade disabled — decisions logged, no orders submitted")
                return

        # Get account state for risk checks
        from alpaca.trading.client import TradingClient
        from backend.config import settings
        try:
            tc = TradingClient(
                api_key=settings.alpaca_paper_api_key,
                secret_key=settings.alpaca_paper_secret_key,
                paper=True,
            )
            from backend.execution.dead_mans_switch import record_success
            acct = tc.get_account()
            record_success()
            portfolio_value = float(acct.portfolio_value)
            cash_balance = float(acct.cash)
        except Exception as e:
            logger.error("Cannot get account state: %s — skipping execution", e)
            return

        import datetime as dt
        now_utc = dt.datetime.now(dt.timezone.utc)

        for decision in decisions:
            if decision.action in (None, "hold"):
                continue
            with SessionLocal() as db:
                risk = evaluate(
                    db=db,
                    ticker=decision.ticker,
                    side=decision.action,
                    action=decision.action,
                    price=_get_current_price(decision.ticker),
                    portfolio_value=portfolio_value,
                    cash_balance=cash_balance,
                    now_utc=now_utc,
                )
                decision.risk_approved = risk.approved
                decision.risk_rejection_code = risk.rejection_code
                decision.risk_original_qty = risk.original_qty
                decision.risk_approved_qty = risk.approved_qty
                db.merge(decision)
                db.commit()

            if risk.approved:
                result = await asyncio.to_thread(
                    submit_order, decision, risk, decision.action
                )
                if result.status not in ("rejected", "dry_run"):
                    await asyncio.to_thread(track_fill, result)

    except Exception as e:
        logger.exception("Decision cycle failed: %s", e)


async def end_of_day_snapshot_job() -> None:
    logger.info("End-of-day snapshot job starting")
    try:
        from backend.data.pipeline import run_pipeline
        await asyncio.to_thread(_take_eod_snapshot)
    except Exception as e:
        logger.exception("EOD snapshot failed: %s", e)


def _take_eod_snapshot() -> None:
    from datetime import date, datetime, timezone
    from backend.database import SessionLocal
    from backend.models import DailySnapshot, Config, Position, Order, Fill
    from alpaca.trading.client import TradingClient
    from backend.config import settings

    try:
        tc = TradingClient(
            api_key=settings.alpaca_paper_api_key,
            secret_key=settings.alpaca_paper_secret_key,
            paper=True,
        )
        acct = tc.get_account()
        portfolio_value = float(acct.portfolio_value)
        cash_balance = float(acct.cash)
        equity = float(acct.equity)
    except Exception as e:
        logger.error("EOD snapshot: cannot get account: %s", e)
        return

    today = date.today().isoformat()
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    with SessionLocal() as db:
        # SPY close price
        from backend.data.market_data import fetch_daily_bars
        import asyncio
        spy_bars = fetch_daily_bars("SPY")
        spy_close = float(spy_bars.iloc[-1]["close"]) if not spy_bars.empty else 0.0

        # Previous portfolio value (for daily P&L)
        from backend.models import DailySnapshot as DS
        prev = db.query(DS).order_by(DS.snapshot_date.desc()).first()
        prev_value = prev.portfolio_value if prev else portfolio_value

        daily_pnl = portfolio_value - prev_value
        daily_pnl_pct = daily_pnl / prev_value if prev_value > 0 else 0.0

        # SPY return since inception
        inception = db.query(DS).order_by(DS.snapshot_date.asc()).first()
        inception_spy = inception.spy_close if inception else spy_close
        spy_return_pct = (spy_close - inception_spy) / inception_spy if inception_spy > 0 else 0.0

        # Inception portfolio value
        inception_portfolio = inception.portfolio_value if inception else portfolio_value
        cumulative_pnl_pct = (portfolio_value - inception_portfolio) / inception_portfolio if inception_portfolio > 0 else 0.0

        # Trades today
        trades_today = (
            db.query(Order)
            .filter(Order.submitted_at >= today, Order.status.in_(["filled", "partially_filled"]))
            .count()
        )

        existing = db.query(DailySnapshot).filter(DailySnapshot.snapshot_date == today).first()
        if existing:
            existing.portfolio_value = portfolio_value
            existing.cash_balance = cash_balance
            existing.equity_value = equity
            existing.daily_pnl = daily_pnl
            existing.daily_pnl_pct = daily_pnl_pct
            existing.cumulative_pnl_pct = cumulative_pnl_pct
            existing.spy_close = spy_close
            existing.spy_return_pct = spy_return_pct
            existing.trades_today = trades_today
        else:
            snap = DailySnapshot(
                snapshot_date=today,
                portfolio_value=portfolio_value,
                cash_balance=cash_balance,
                equity_value=equity,
                daily_pnl=daily_pnl,
                daily_pnl_pct=daily_pnl_pct,
                cumulative_pnl_pct=cumulative_pnl_pct,
                spy_close=spy_close,
                spy_return_pct=spy_return_pct,
                trades_today=trades_today,
            )
            db.add(snap)
        db.commit()
    logger.info("EOD snapshot saved for %s: portfolio=%.2f", today, portfolio_value)


async def weekly_report_job() -> None:
    logger.info("Weekly report job starting")
    try:
        from backend.analyst.report_builder import build_and_send_report
        await asyncio.to_thread(build_and_send_report)
    except Exception as e:
        logger.exception("Weekly report failed: %s", e)


async def heartbeat_job() -> None:
    from backend.execution.dead_mans_switch import heartbeat
    await asyncio.to_thread(heartbeat)


def register_jobs() -> None:
    """Register all scheduled jobs on the global scheduler instance."""
    scheduler.add_job(
        decision_cycle_job,
        CronTrigger(
            day_of_week="mon-fri",
            hour="9-15",
            minute="*/15",
            timezone="America/New_York",
        ),
        id="decision_cycle",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=600,
        replace_existing=True,
    )
    scheduler.add_job(
        end_of_day_snapshot_job,
        CronTrigger(day_of_week="mon-fri", hour=16, minute=5, timezone="America/New_York"),
        id="eod_snapshot",
        max_instances=1,
        replace_existing=True,
    )
    scheduler.add_job(
        weekly_report_job,
        CronTrigger(day_of_week="sat", hour=8, minute=0, timezone="America/New_York"),
        id="weekly_report",
        max_instances=1,
        replace_existing=True,
    )
    scheduler.add_job(
        heartbeat_job,
        IntervalTrigger(seconds=60),
        id="heartbeat",
        max_instances=1,
        replace_existing=True,
    )
    logger.info("Scheduler jobs registered")


def _get_current_price(ticker: str) -> float:
    """Quick last-price lookup for risk sizing."""
    try:
        from backend.data.market_data import fetch_15min_bars
        bars = fetch_15min_bars(ticker)
        if not bars.empty:
            return float(bars.iloc[-1]["close"])
    except Exception:
        pass
    return 1.0
