"""
Poll Alpaca for fill status after order submission, apply simulated slippage,
update positions and orders tables.
"""
import logging
import time
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from backend.config import settings
from backend.database import SessionLocal
from backend.execution.notifier import send_trade_alert
from backend.execution.order_manager import OrderResult
from backend.models import Config, Fill, Order, Position

logger = logging.getLogger(__name__)

POLL_INTERVAL_S = 5
POLL_TIMEOUT_S = 60


def track_fill(order_result: OrderResult) -> None:
    """
    Poll for fill status. Writes Fill rows, updates Position, sends trade alert.
    No-op in dry_run mode.
    """
    if order_result.dry_run or not order_result.broker_order_id:
        return

    client_order_id = order_result.client_order_id
    deadline = time.time() + POLL_TIMEOUT_S

    from alpaca.trading.client import TradingClient
    client = TradingClient(
        api_key=settings.alpaca_paper_api_key,
        secret_key=settings.alpaca_paper_secret_key,
        paper=True,
    )

    last_status = order_result.status
    while time.time() < deadline:
        try:
            order = client.get_order_by_client_id(client_order_id)
            status = str(order.status.value) if hasattr(order.status, "value") else str(order.status)

            if status in ("filled", "partially_filled"):
                _record_fill(order, client_order_id, status)
                if status == "partially_filled" and time.time() >= deadline:
                    _cancel_remainder(client, str(order.id), client_order_id)
                return

            if status in ("cancelled", "rejected", "expired"):
                _update_order_status(client_order_id, status)
                return

            last_status = status
            time.sleep(POLL_INTERVAL_S)

        except Exception as e:
            logger.warning("Fill poll error for %s: %s", client_order_id, e)
            time.sleep(POLL_INTERVAL_S)

    # Timeout — if partially filled, cancel remainder
    try:
        order = client.get_order_by_client_id(client_order_id)
        status = str(order.status.value) if hasattr(order.status, "value") else str(order.status)
        if status == "partially_filled":
            _record_fill(order, client_order_id, "partially_filled_then_cancelled")
            _cancel_remainder(client, str(order.id), client_order_id)
        else:
            _update_order_status(client_order_id, status)
    except Exception as e:
        logger.error("Fill tracker timeout cleanup error: %s", e)


def _record_fill(alpaca_order, client_order_id: str, final_status: str) -> None:
    filled_qty = float(alpaca_order.filled_qty or 0)
    filled_avg = float(alpaca_order.filled_avg_price or 0)

    if filled_qty <= 0 or filled_avg <= 0:
        return

    filled_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    side = str(alpaca_order.side.value) if hasattr(alpaca_order.side, "value") else str(alpaca_order.side)

    with SessionLocal() as db:
        cfg = db.query(Config).first()
        slippage_bps = cfg.slippage_bps if cfg else 5

        if side == "buy":
            effective_price = filled_avg * (1 + slippage_bps / 10000)
        else:
            effective_price = filled_avg * (1 - slippage_bps / 10000)

        order_row = db.query(Order).filter(Order.client_order_id == client_order_id).first()
        if not order_row:
            logger.error("Order row not found for fill: %s", client_order_id)
            return

        order_row.status = final_status
        order_row.broker_order_id = str(alpaca_order.id)

        fill = Fill(
            order_id=order_row.id,
            fill_qty=filled_qty,
            fill_price=filled_avg,
            slippage_bps=slippage_bps,
            effective_price=effective_price,
            filled_at=filled_at,
            broker_fill_id=str(alpaca_order.id),
        )
        db.add(fill)

        # Upsert position
        ticker = order_row.ticker
        position = db.query(Position).filter(Position.ticker == ticker).first()
        if side == "buy":
            if position:
                total_qty = position.qty + filled_qty
                position.avg_entry_price = (
                    (position.avg_entry_price * position.qty + effective_price * filled_qty)
                    / total_qty
                )
                position.qty = total_qty
            else:
                position = Position(
                    ticker=ticker,
                    qty=filled_qty,
                    avg_entry_price=effective_price,
                    last_updated=filled_at,
                )
                db.add(position)
        else:
            if position:
                position.qty = max(0.0, position.qty - filled_qty)
                if position.qty == 0:
                    db.delete(position)

        db.commit()

    send_trade_alert(
        ticker=order_row.ticker,
        side=side,
        qty=filled_qty,
        price=effective_price,
        dry_run=False,
    )
    logger.info("Fill recorded: %s %s %.4f @ %.4f (slippage %dbps)", side, order_row.ticker, filled_qty, effective_price, slippage_bps)


def _cancel_remainder(client, broker_order_id: str, client_order_id: str) -> None:
    try:
        client.cancel_order_by_id(broker_order_id)
        _update_order_status(client_order_id, "partially_filled_then_cancelled")
        logger.info("Cancelled remainder for order %s", client_order_id)
    except Exception as e:
        logger.error("Failed to cancel remainder for %s: %s", client_order_id, e)


def _update_order_status(client_order_id: str, status: str) -> None:
    with SessionLocal() as db:
        order = db.query(Order).filter(Order.client_order_id == client_order_id).first()
        if order:
            order.status = status
            db.commit()
