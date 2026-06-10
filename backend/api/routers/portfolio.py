from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from backend.api.deps import get_db
from backend.models import DailySnapshot, Position

router = APIRouter(tags=["portfolio"])


@router.get("/portfolio")
def get_portfolio(db: Session = Depends(get_db)):
    positions = db.query(Position).all()
    today_snap = (
        db.query(DailySnapshot)
        .order_by(DailySnapshot.snapshot_date.desc())
        .first()
    )
    return {
        "positions": [
            {
                "ticker": p.ticker,
                "qty": p.qty,
                "avg_entry_price": p.avg_entry_price,
                "current_price": p.current_price,
                "unrealized_pnl": p.unrealized_pnl,
                "last_updated": p.last_updated,
            }
            for p in positions
        ],
        "cash_balance": today_snap.cash_balance if today_snap else None,
        "portfolio_value": today_snap.portfolio_value if today_snap else None,
        "equity_value": today_snap.equity_value if today_snap else None,
        "daily_pnl": today_snap.daily_pnl if today_snap else None,
        "daily_pnl_pct": today_snap.daily_pnl_pct if today_snap else None,
    }


@router.get("/portfolio/history")
def get_portfolio_history(
    days: int = Query(default=30, ge=1, le=365),
    db: Session = Depends(get_db),
):
    snaps = (
        db.query(DailySnapshot)
        .order_by(DailySnapshot.snapshot_date.desc())
        .limit(days)
        .all()
    )
    return [
        {
            "date": s.snapshot_date,
            "portfolio_value": s.portfolio_value,
            "cash_balance": s.cash_balance,
            "daily_pnl": s.daily_pnl,
            "daily_pnl_pct": s.daily_pnl_pct,
            "cumulative_pnl_pct": s.cumulative_pnl_pct,
            "spy_close": s.spy_close,
            "spy_return_pct": s.spy_return_pct,
        }
        for s in reversed(snaps)
    ]


@router.get("/portfolio/benchmark")
def get_benchmark(
    days: int = Query(default=30, ge=1, le=365),
    db: Session = Depends(get_db),
):
    snaps = (
        db.query(DailySnapshot)
        .order_by(DailySnapshot.snapshot_date.desc())
        .limit(days)
        .all()
    )
    snaps = list(reversed(snaps))
    return {
        "dates": [s.snapshot_date for s in snaps],
        "portfolio_pct": [s.cumulative_pnl_pct for s in snaps],
        "spy_pct": [s.spy_return_pct for s in snaps],
    }
