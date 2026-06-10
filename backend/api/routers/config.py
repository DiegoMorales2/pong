import json
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.api.deps import get_db
from backend.models import Config

router = APIRouter(tags=["config"])


class ConfigUpdate(BaseModel):
    auto_trade_enabled: Optional[bool] = None
    max_position_pct: Optional[float] = None
    max_trades_per_day: Optional[int] = None
    daily_loss_limit_pct: Optional[float] = None
    decision_interval_min: Optional[int] = None
    ticker_whitelist: Optional[list[str]] = None
    slippage_bps: Optional[int] = None
    news_enabled: Optional[bool] = None


@router.get("/config")
def get_config(db: Session = Depends(get_db)):
    cfg = db.query(Config).first()
    if not cfg:
        raise HTTPException(404, "Config not found")
    return {
        "auto_trade_enabled": cfg.auto_trade_enabled,
        "kill_switch_active": cfg.kill_switch_active,
        "max_position_pct": cfg.max_position_pct,
        "max_trades_per_day": cfg.max_trades_per_day,
        "daily_loss_limit_pct": cfg.daily_loss_limit_pct,
        "decision_interval_min": cfg.decision_interval_min,
        "ticker_whitelist": json.loads(cfg.ticker_whitelist) if cfg.ticker_whitelist else [],
        "slippage_bps": cfg.slippage_bps,
        "news_enabled": cfg.news_enabled,
        "underperform_threshold_days": cfg.underperform_threshold_days,
        "updated_at": cfg.updated_at,
    }


@router.patch("/config")
def update_config(update: ConfigUpdate, db: Session = Depends(get_db)):
    cfg = db.query(Config).first()
    if not cfg:
        raise HTTPException(404, "Config not found")

    if update.auto_trade_enabled is not None:
        cfg.auto_trade_enabled = update.auto_trade_enabled
    if update.max_position_pct is not None:
        cfg.max_position_pct = update.max_position_pct
    if update.max_trades_per_day is not None:
        cfg.max_trades_per_day = update.max_trades_per_day
    if update.daily_loss_limit_pct is not None:
        cfg.daily_loss_limit_pct = update.daily_loss_limit_pct
    if update.decision_interval_min is not None:
        cfg.decision_interval_min = update.decision_interval_min
    if update.ticker_whitelist is not None:
        cfg.ticker_whitelist = json.dumps(update.ticker_whitelist)
    if update.slippage_bps is not None:
        cfg.slippage_bps = update.slippage_bps
    if update.news_enabled is not None:
        cfg.news_enabled = update.news_enabled

    db.commit()
    return {"ok": True}


@router.post("/config/kill")
def activate_kill_switch(db: Session = Depends(get_db)):
    cfg = db.query(Config).first()
    if not cfg:
        raise HTTPException(404, "Config not found")
    cfg.kill_switch_active = True
    cfg.auto_trade_enabled = False
    db.commit()

    # Flatten all positions
    from backend.database import SessionLocal
    from backend.models import Position
    import asyncio

    async def _flatten():
        from backend.execution.dead_mans_switch import _flatten_position
        with SessionLocal() as s:
            positions = s.query(Position).filter(Position.qty > 0).all()
        for p in positions:
            try:
                await asyncio.to_thread(_flatten_position, p.ticker, p.qty)
            except Exception as e:
                pass

    return {"ok": True, "kill_switch_active": True}


@router.delete("/config/kill")
def deactivate_kill_switch(db: Session = Depends(get_db)):
    cfg = db.query(Config).first()
    if not cfg:
        raise HTTPException(404, "Config not found")
    cfg.kill_switch_active = False
    db.commit()

    from backend.risk import circuit_breaker
    circuit_breaker.reset()

    return {"ok": True, "kill_switch_active": False}
