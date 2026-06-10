"""
Compute weekly performance statistics from DB.
"""
from datetime import date, datetime, timedelta

from sqlalchemy.orm import Session

from backend.models import DailySnapshot, Fill, Order


def compute_weekly_stats(db: Session, week_start: date, week_end: date) -> dict:
    """
    Compute performance statistics for the given week.
    Returns a dict matching the WeeklyPerformanceReport columns.
    """
    start_str = week_start.isoformat()
    end_str = week_end.isoformat()

    # Daily snapshots for the week
    snaps = (
        db.query(DailySnapshot)
        .filter(
            DailySnapshot.snapshot_date >= start_str,
            DailySnapshot.snapshot_date <= end_str,
        )
        .order_by(DailySnapshot.snapshot_date.asc())
        .all()
    )

    # Orders and fills for the week
    orders = (
        db.query(Order)
        .filter(
            Order.submitted_at >= start_str,
            Order.status.in_(["filled", "partially_filled"]),
        )
        .all()
    )

    total_trades = len(orders)
    winning_trades = 0
    losing_trades = 0
    gross_pnl = 0.0

    # Compute per-trade P&L from fills
    trade_pnls = []
    for order in orders:
        fills = db.query(Fill).filter(Fill.order_id == order.id).all()
        if not fills:
            continue
        trade_value = sum(f.fill_qty * f.effective_price for f in fills)
        trade_qty = sum(f.fill_qty for f in fills)
        if order.side == "buy":
            gross_pnl -= trade_value  # cost
        else:
            gross_pnl += trade_value  # proceeds
            trade_pnls.append(trade_value)  # simplified: mark sell P&L

    # Win rate based on orders (simplified: sell orders that are profitable)
    for order in orders:
        if order.side == "sell":
            fills = db.query(Fill).filter(Fill.order_id == order.id).all()
            if fills:
                sell_value = sum(f.fill_qty * f.effective_price for f in fills)
                # We'd need to track cost basis properly here — placeholder
                if sell_value > 0:
                    winning_trades += 1
                else:
                    losing_trades += 1

    win_rate = (winning_trades / max(total_trades, 1)) * 100

    # Portfolio return over the week
    portfolio_return_pct = 0.0
    spy_return_pct = 0.0
    if snaps:
        first_val = snaps[0].portfolio_value
        last_val = snaps[-1].portfolio_value
        if first_val > 0:
            portfolio_return_pct = (last_val - first_val) / first_val * 100

        first_spy = snaps[0].spy_close
        last_spy = snaps[-1].spy_close
        if first_spy > 0:
            spy_return_pct = (last_spy - first_spy) / first_spy * 100

    # Max drawdown over the week
    max_drawdown = 0.0
    if snaps:
        peak = snaps[0].portfolio_value
        for s in snaps:
            if s.portfolio_value > peak:
                peak = s.portfolio_value
            drawdown = (peak - s.portfolio_value) / peak if peak > 0 else 0
            if drawdown > max_drawdown:
                max_drawdown = drawdown

    alpha = portfolio_return_pct - spy_return_pct

    return {
        "week_start": start_str,
        "week_end": end_str,
        "total_trades": total_trades,
        "winning_trades": winning_trades,
        "losing_trades": losing_trades,
        "win_rate_pct": round(win_rate, 2),
        "gross_pnl": round(gross_pnl, 2),
        "net_pnl": round(gross_pnl, 2),
        "max_drawdown_pct": round(max_drawdown * 100, 4),
        "portfolio_return_pct": round(portfolio_return_pct, 4),
        "spy_return_pct": round(spy_return_pct, 4),
        "alpha": round(alpha, 4),
        "sharpe_ratio": None,
    }
