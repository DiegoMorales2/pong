from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session, joinedload

from backend.api.deps import get_db
from backend.models import Fill, Order

router = APIRouter(tags=["trades"])


@router.get("/trades")
def list_trades(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    offset = (page - 1) * page_size
    orders = (
        db.query(Order)
        .options(joinedload(Order.fills))
        .order_by(Order.submitted_at.desc())
        .offset(offset)
        .limit(page_size)
        .all()
    )
    total = db.query(Order).count()

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "trades": [
            {
                "id": o.id,
                "client_order_id": o.client_order_id,
                "broker_order_id": o.broker_order_id,
                "ticker": o.ticker,
                "side": o.side,
                "qty": o.qty,
                "submitted_at": o.submitted_at,
                "status": o.status,
                "fills": [
                    {
                        "fill_qty": f.fill_qty,
                        "fill_price": f.fill_price,
                        "effective_price": f.effective_price,
                        "slippage_bps": f.slippage_bps,
                        "filled_at": f.filled_at,
                    }
                    for f in o.fills
                ],
            }
            for o in orders
        ],
    }
