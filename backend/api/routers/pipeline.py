import json
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from backend.api.deps import get_db
from backend.models import MarketSnapshot, PipelineRun

router = APIRouter(tags=["pipeline"])

_GAP_THRESHOLD_MIN = 20


@router.get("/pipeline")
def get_pipeline_health(db: Session = Depends(get_db)):
    run = db.query(PipelineRun).order_by(PipelineRun.run_at.desc()).first()
    if not run:
        return {"status": "no_runs", "tickers": []}

    snapshots = (
        db.query(MarketSnapshot)
        .filter(MarketSnapshot.pipeline_run_id == run.id)
        .all()
    )
    now = datetime.now(timezone.utc)

    ticker_health = []
    for s in snapshots:
        try:
            bar_dt = datetime.fromisoformat(s.bar_time.replace("Z", "+00:00"))
            gap_min = (now - bar_dt).total_seconds() / 60
            stale = gap_min > _GAP_THRESHOLD_MIN
        except Exception:
            gap_min = None
            stale = True

        ticker_health.append(
            {
                "ticker": s.ticker,
                "bar_time": s.bar_time,
                "close": s.close,
                "gap_min": round(gap_min, 1) if gap_min is not None else None,
                "stale": stale,
                "has_indicators": s.rsi_14 is not None,
                "has_news": s.news_headlines is not None,
                "rsi_14": s.rsi_14,
            }
        )

    return {
        "run_id": run.id,
        "run_at": run.run_at,
        "tickers_ok": json.loads(run.tickers_ok),
        "tickers_failed": json.loads(run.tickers_failed),
        "indicators_ok": run.indicators_ok,
        "news_ok": run.news_ok,
        "duration_ms": run.duration_ms,
        "error_detail": run.error_detail,
        "tickers": ticker_health,
    }


@router.get("/pipeline/history")
def get_pipeline_history(
    limit: int = Query(default=48, ge=1, le=200),
    db: Session = Depends(get_db),
):
    runs = (
        db.query(PipelineRun)
        .order_by(PipelineRun.run_at.desc())
        .limit(limit)
        .all()
    )
    return [
        {
            "id": r.id,
            "run_at": r.run_at,
            "tickers_ok_count": len(json.loads(r.tickers_ok)),
            "tickers_failed": json.loads(r.tickers_failed),
            "indicators_ok": r.indicators_ok,
            "news_ok": r.news_ok,
            "duration_ms": r.duration_ms,
            "error_detail": r.error_detail,
        }
        for r in reversed(runs)
    ]
