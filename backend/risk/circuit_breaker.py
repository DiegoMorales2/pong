"""
Daily loss circuit breaker — checks today's P&L against the configured limit.
Sets kill_switch_active in config if triggered.
"""
import logging
from datetime import date

from sqlalchemy.orm import Session

from backend.models import Config, DailySnapshot

logger = logging.getLogger(__name__)

# In-memory cache so the DB isn't queried on every single rule check
_circuit_breaker_active: bool = False


def is_active() -> bool:
    return _circuit_breaker_active


def check_and_update(db: Session) -> bool:
    """
    Query today's daily snapshot and config. If portfolio is down >= daily_loss_limit_pct,
    activate the circuit breaker in DB and in memory.
    Returns True if circuit breaker is now active.
    """
    global _circuit_breaker_active

    cfg = db.query(Config).first()
    if not cfg:
        return False

    if cfg.kill_switch_active:
        _circuit_breaker_active = True
        return True

    today = date.today().isoformat()
    snapshot = db.query(DailySnapshot).filter(DailySnapshot.snapshot_date == today).first()

    if snapshot is None:
        _circuit_breaker_active = False
        return False

    # daily_pnl_pct is already negative for losses (e.g. -0.023 for -2.3%)
    if snapshot.daily_pnl_pct <= -cfg.daily_loss_limit_pct:
        if not _circuit_breaker_active:
            logger.warning(
                "Circuit breaker triggered: daily P&L %.2f%% <= -%.2f%%",
                snapshot.daily_pnl_pct * 100,
                cfg.daily_loss_limit_pct * 100,
            )
            cfg.kill_switch_active = True
            snapshot.circuit_breaker_hit = True
            db.commit()

            # Send alert
            try:
                from backend.execution.notifier import send_email
                send_email(
                    subject="CIRCUIT BREAKER TRIGGERED — Trading halted",
                    body=(
                        f"Daily loss limit reached: {snapshot.daily_pnl_pct * 100:.2f}% "
                        f"(limit: {cfg.daily_loss_limit_pct * 100:.2f}%). "
                        "All new trades are blocked for today."
                    ),
                )
            except Exception as e:
                logger.error("Failed to send circuit breaker alert: %s", e)

        _circuit_breaker_active = True
        return True

    _circuit_breaker_active = False
    return False


def reset() -> None:
    """Reset in-memory state (used in tests)."""
    global _circuit_breaker_active
    _circuit_breaker_active = False
