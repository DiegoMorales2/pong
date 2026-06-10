from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session, joinedload

from backend.api.deps import get_db
from backend.models import AnalystSuggestion, WeeklyPerformanceReport

router = APIRouter(tags=["analyst"])


class SuggestionUpdate(BaseModel):
    status: str  # approved | rejected
    approved_by: str | None = None


@router.get("/analyst/reports")
def list_reports(
    page: int = Query(default=1, ge=1),
    db: Session = Depends(get_db),
):
    reports = (
        db.query(WeeklyPerformanceReport)
        .order_by(WeeklyPerformanceReport.week_start.desc())
        .offset((page - 1) * 20)
        .limit(20)
        .all()
    )
    return [
        {
            "id": r.id,
            "week_start": r.week_start,
            "week_end": r.week_end,
            "generated_at": r.generated_at,
            "win_rate_pct": r.win_rate_pct,
            "alpha": r.alpha,
            "portfolio_return_pct": r.portfolio_return_pct,
            "spy_return_pct": r.spy_return_pct,
            "total_trades": r.total_trades,
        }
        for r in reports
    ]


@router.get("/analyst/reports/{report_id}")
def get_report(report_id: int, db: Session = Depends(get_db)):
    report = (
        db.query(WeeklyPerformanceReport)
        .options(joinedload(WeeklyPerformanceReport.suggestions))
        .filter(WeeklyPerformanceReport.id == report_id)
        .first()
    )
    if not report:
        raise HTTPException(404, "Report not found")
    return {
        "id": report.id,
        "week_start": report.week_start,
        "week_end": report.week_end,
        "generated_at": report.generated_at,
        "total_trades": report.total_trades,
        "winning_trades": report.winning_trades,
        "losing_trades": report.losing_trades,
        "win_rate_pct": report.win_rate_pct,
        "gross_pnl": report.gross_pnl,
        "net_pnl": report.net_pnl,
        "max_drawdown_pct": report.max_drawdown_pct,
        "portfolio_return_pct": report.portfolio_return_pct,
        "spy_return_pct": report.spy_return_pct,
        "alpha": report.alpha,
        "sharpe_ratio": report.sharpe_ratio,
        "report_text": report.report_text,
        "suggestions": [
            {
                "id": s.id,
                "suggestion": s.suggestion,
                "evidence": s.evidence,
                "expected_effect": s.expected_effect,
                "priority": s.priority,
                "status": s.status,
                "approved_by": s.approved_by,
                "approved_at": s.approved_at,
            }
            for s in sorted(report.suggestions, key=lambda x: x.priority)
        ],
    }


@router.patch("/analyst/suggestions/{suggestion_id}")
def update_suggestion(
    suggestion_id: int,
    update: SuggestionUpdate,
    db: Session = Depends(get_db),
):
    if update.status not in ("approved", "rejected"):
        raise HTTPException(400, "status must be 'approved' or 'rejected'")

    s = db.query(AnalystSuggestion).filter(AnalystSuggestion.id == suggestion_id).first()
    if not s:
        raise HTTPException(404, "Suggestion not found")

    from datetime import datetime, timezone
    s.status = update.status
    s.approved_by = update.approved_by
    s.approved_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    db.commit()
    return {"ok": True}


@router.post("/analyst/trigger")
def trigger_report(db: Session = Depends(get_db)):
    """Dev-only: manually trigger the weekly analyst report."""
    from backend.analyst.report_builder import build_and_send_report
    try:
        report = build_and_send_report()
        return {"ok": True, "report_id": report.id if report else None}
    except Exception as e:
        raise HTTPException(500, str(e))
