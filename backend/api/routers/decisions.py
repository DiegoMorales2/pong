from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from backend.api.deps import get_db
from backend.models import Decision

router = APIRouter(tags=["decisions"])


@router.get("/decisions")
def list_decisions(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    ticker: str | None = None,
    db: Session = Depends(get_db),
):
    q = db.query(Decision)
    if ticker:
        q = q.filter(Decision.ticker == ticker.upper())
    total = q.count()
    decisions = q.order_by(Decision.decided_at.desc()).offset((page - 1) * page_size).limit(page_size).all()

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "decisions": [_serialize(d) for d in decisions],
    }


@router.get("/decisions/{decision_id}")
def get_decision(decision_id: int, db: Session = Depends(get_db)):
    d = db.query(Decision).filter(Decision.id == decision_id).first()
    if not d:
        raise HTTPException(404, "Decision not found")
    return _serialize(d, full=True)


def _serialize(d: Decision, full: bool = False) -> dict:
    result = {
        "id": d.id,
        "ticker": d.ticker,
        "decided_at": d.decided_at,
        "action": d.action,
        "confidence": d.confidence,
        "reasoning": d.reasoning,
        "risk_approved": d.risk_approved,
        "risk_rejection_code": d.risk_rejection_code,
        "risk_approved_qty": d.risk_approved_qty,
        "parse_error": d.parse_error,
        "order_id": d.order_id,
    }
    if full:
        result["prompt_sent"] = d.prompt_sent
        result["raw_response"] = d.raw_response
    return result
