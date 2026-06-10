"""
Idempotent order submission. client_order_id prevents duplicates on retry/restart.
"""
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import uuid4

from alpaca.trading.client import TradingClient
from alpaca.trading.enums import OrderSide, TimeInForce
from alpaca.trading.requests import MarketOrderRequest

from backend.config import settings
from backend.database import SessionLocal
from backend.models import Decision, Order
from backend.risk.risk_manager import RiskDecision

logger = logging.getLogger(__name__)


@dataclass
class OrderResult:
    client_order_id: str
    broker_order_id: str | None
    status: str
    error: str | None = None
    dry_run: bool = False


_trading_client: TradingClient | None = None


def _get_trading_client() -> TradingClient:
    global _trading_client
    if _trading_client is None:
        _trading_client = TradingClient(
            api_key=settings.alpaca_paper_api_key,
            secret_key=settings.alpaca_paper_secret_key,
            paper=True,
        )
    return _trading_client


def submit_order(
    decision: Decision,
    risk: RiskDecision,
    side: str,
) -> OrderResult:
    """
    Submit a market order to Alpaca (or simulate in DRY_RUN mode).
    Idempotent: if client_order_id already exists in DB, returns existing record.
    """
    ticker = decision.ticker
    qty = risk.approved_qty
    client_order_id = f"ptb-{ticker}-{uuid4().hex[:12]}"
    submitted_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    with SessionLocal() as db:
        # Idempotency check — shouldn't normally trigger, but guards against restarts
        existing = db.query(Order).filter(Order.client_order_id == client_order_id).first()
        if existing:
            logger.info("Order %s already exists — skipping duplicate submission", client_order_id)
            return OrderResult(
                client_order_id=existing.client_order_id,
                broker_order_id=existing.broker_order_id,
                status=existing.status,
            )

        if settings.dry_run:
            logger.info("[DRY RUN] Would submit %s %s %.4f %s", side.upper(), qty, ticker, client_order_id)
            order_row = Order(
                client_order_id=client_order_id,
                broker_order_id=None,
                decision_id=decision.id,
                ticker=ticker,
                side=side,
                qty=qty,
                submitted_at=submitted_at,
                status="dry_run",
            )
            db.add(order_row)
            db.commit()
            return OrderResult(
                client_order_id=client_order_id,
                broker_order_id=None,
                status="dry_run",
                dry_run=True,
            )

        # Real submission
        try:
            client = _get_trading_client()
            alpaca_side = OrderSide.BUY if side == "buy" else OrderSide.SELL
            req = MarketOrderRequest(
                symbol=ticker,
                qty=round(qty, 4),
                side=alpaca_side,
                time_in_force=TimeInForce.DAY,
                client_order_id=client_order_id,
            )
            alpaca_order = client.submit_order(req)
            broker_id = str(alpaca_order.id)
            status = str(alpaca_order.status.value) if hasattr(alpaca_order.status, "value") else str(alpaca_order.status)

            order_row = Order(
                client_order_id=client_order_id,
                broker_order_id=broker_id,
                decision_id=decision.id,
                ticker=ticker,
                side=side,
                qty=qty,
                submitted_at=submitted_at,
                status=status,
            )
            db.add(order_row)
            db.commit()

            logger.info("Order submitted: %s %s %.4f %s → broker %s", side, qty, ticker, client_order_id, broker_id)
            return OrderResult(
                client_order_id=client_order_id,
                broker_order_id=broker_id,
                status=status,
            )

        except Exception as e:
            error_str = str(e)
            logger.error("Order submission failed for %s: %s", ticker, e)
            order_row = Order(
                client_order_id=client_order_id,
                broker_order_id=None,
                decision_id=decision.id,
                ticker=ticker,
                side=side,
                qty=qty,
                submitted_at=submitted_at,
                status="rejected",
                error_detail=error_str,
            )
            db.add(order_row)
            db.commit()
            return OrderResult(
                client_order_id=client_order_id,
                broker_order_id=None,
                status="rejected",
                error=error_str,
            )
