"""
Dead man's switch: if broker connectivity is lost for 3+ consecutive heartbeat failures
while positions are open, flatten all positions and activate the kill switch.
"""
import logging
from datetime import datetime, timezone

from backend.config import settings
from backend.database import SessionLocal
from backend.models import Config, Position

logger = logging.getLogger(__name__)

_consecutive_failures: int = 0
_max_failures: int = 3

last_successful_broker_call: datetime | None = None


def record_success() -> None:
    global _consecutive_failures, last_successful_broker_call
    _consecutive_failures = 0
    last_successful_broker_call = datetime.now(timezone.utc)


def heartbeat() -> None:
    """Called by APScheduler every 60s. Checks broker connectivity."""
    global _consecutive_failures

    try:
        from alpaca.trading.client import TradingClient
        client = TradingClient(
            api_key=settings.alpaca_paper_api_key,
            secret_key=settings.alpaca_paper_secret_key,
            paper=True,
        )
        client.get_account()
        record_success()
        logger.debug("Heartbeat OK")

    except Exception as e:
        _consecutive_failures += 1
        logger.warning(
            "Heartbeat failure %d/%d: %s",
            _consecutive_failures,
            _max_failures,
            e,
        )

        if _consecutive_failures >= _max_failures:
            _trigger_dead_mans_switch()


def _trigger_dead_mans_switch() -> None:
    logger.critical("DEAD MAN'S SWITCH TRIGGERED — flattening all positions")

    with SessionLocal() as db:
        positions = db.query(Position).filter(Position.qty > 0).all()
        if not positions:
            logger.info("Dead man's switch: no positions to flatten")
            return

        cfg = db.query(Config).first()
        if cfg:
            cfg.kill_switch_active = True
            db.commit()

    # Flatten each position
    for pos in positions:
        try:
            _flatten_position(pos.ticker, pos.qty)
        except Exception as e:
            logger.error("Failed to flatten %s: %s", pos.ticker, e)

    # Alert
    try:
        from backend.execution.notifier import send_email
        send_email(
            subject="DEAD MAN'S SWITCH TRIGGERED — all positions flattened",
            body=(
                f"Lost broker connectivity for {_max_failures} consecutive heartbeats.\n"
                f"Flattened positions: {[p.ticker for p in positions]}\n"
                "Kill switch is now ACTIVE."
            ),
        )
    except Exception as e:
        logger.error("Failed to send dead man's switch alert: %s", e)


def _flatten_position(ticker: str, qty: float) -> None:
    from alpaca.trading.client import TradingClient
    from alpaca.trading.enums import OrderSide, TimeInForce
    from alpaca.trading.requests import MarketOrderRequest

    client = TradingClient(
        api_key=settings.alpaca_paper_api_key,
        secret_key=settings.alpaca_paper_secret_key,
        paper=True,
    )
    req = MarketOrderRequest(
        symbol=ticker,
        qty=round(qty, 4),
        side=OrderSide.SELL,
        time_in_force=TimeInForce.DAY,
    )
    client.submit_order(req)
    logger.info("Flattened %s: %.4f shares", ticker, qty)
