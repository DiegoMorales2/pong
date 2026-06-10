from datetime import datetime, timezone
from sqlalchemy import (
    Boolean, CheckConstraint, Column, Float, ForeignKey,
    Index, Integer, Text, UniqueConstraint,
)
from sqlalchemy.orm import relationship

from backend.database import Base


def _utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Config(Base):
    __tablename__ = "config"
    __table_args__ = (CheckConstraint("id = 1", name="single_row"),)

    id = Column(Integer, primary_key=True, default=1)
    auto_trade_enabled = Column(Boolean, nullable=False, default=False)
    kill_switch_active = Column(Boolean, nullable=False, default=False)
    max_position_pct = Column(Float, nullable=False, default=0.05)
    max_trades_per_day = Column(Integer, nullable=False, default=3)
    daily_loss_limit_pct = Column(Float, nullable=False, default=0.02)
    decision_interval_min = Column(Integer, nullable=False, default=15)
    ticker_whitelist = Column(
        Text,
        nullable=False,
        default='["SPY","QQQ","AAPL","MSFT","GOOGL","AMZN","NVDA"]',
    )
    slippage_bps = Column(Integer, nullable=False, default=5)
    news_enabled = Column(Boolean, nullable=False, default=True)
    underperform_threshold_days = Column(Integer, nullable=False, default=90)
    underperform_threshold_pct = Column(Float, nullable=False, default=0.0)
    updated_at = Column(Text, nullable=False, default=_utcnow, onupdate=_utcnow)


class PipelineRun(Base):
    __tablename__ = "pipeline_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    run_at = Column(Text, nullable=False)
    tickers_ok = Column(Text, nullable=False)        # JSON array
    tickers_failed = Column(Text, nullable=False, default="[]")
    indicators_ok = Column(Boolean, nullable=False, default=True)
    news_ok = Column(Boolean, nullable=False, default=True)
    error_detail = Column(Text)
    duration_ms = Column(Integer)

    snapshots = relationship("MarketSnapshot", back_populates="pipeline_run")
    decisions = relationship("Decision", back_populates="pipeline_run")


class MarketSnapshot(Base):
    __tablename__ = "market_snapshots"
    __table_args__ = (
        Index("idx_snapshots_ticker_time", "ticker", "bar_time"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    pipeline_run_id = Column(Integer, ForeignKey("pipeline_runs.id"), nullable=False)
    ticker = Column(Text, nullable=False)
    bar_time = Column(Text, nullable=False)
    open = Column(Float, nullable=False)
    high = Column(Float, nullable=False)
    low = Column(Float, nullable=False)
    close = Column(Float, nullable=False)
    volume = Column(Integer, nullable=False)
    # Indicators — NULL if insufficient data
    rsi_14 = Column(Float)
    macd_line = Column(Float)
    macd_signal = Column(Float)
    macd_hist = Column(Float)
    ema_9 = Column(Float)
    ema_21 = Column(Float)
    ema_50 = Column(Float)
    bb_upper = Column(Float)
    bb_mid = Column(Float)
    bb_lower = Column(Float)
    atr_14 = Column(Float)
    vwap = Column(Float)
    news_headlines = Column(Text)   # JSON array of {title, source, published_at}
    created_at = Column(Text, nullable=False, default=_utcnow)

    pipeline_run = relationship("PipelineRun", back_populates="snapshots")
    decisions = relationship("Decision", back_populates="snapshot")


class Decision(Base):
    __tablename__ = "decisions"
    __table_args__ = (
        Index("idx_decisions_ticker", "ticker", "decided_at"),
        CheckConstraint("action IN ('buy','sell','hold') OR action IS NULL", name="valid_action"),
        CheckConstraint(
            "confidence BETWEEN 0.0 AND 1.0 OR confidence IS NULL",
            name="valid_confidence",
        ),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    pipeline_run_id = Column(Integer, ForeignKey("pipeline_runs.id"), nullable=False)
    snapshot_id = Column(Integer, ForeignKey("market_snapshots.id"))
    decided_at = Column(Text, nullable=False)
    ticker = Column(Text, nullable=False)
    prompt_sent = Column(Text, nullable=False)
    raw_response = Column(Text, nullable=False)
    action = Column(Text)
    confidence = Column(Float)
    reasoning = Column(Text)
    risk_approved = Column(Boolean)
    risk_rejection_code = Column(Text)
    risk_original_qty = Column(Float)
    risk_approved_qty = Column(Float)
    order_id = Column(Text)
    parse_error = Column(Text)
    retry_attempted = Column(Boolean, nullable=False, default=False)
    created_at = Column(Text, nullable=False, default=_utcnow)

    pipeline_run = relationship("PipelineRun", back_populates="decisions")
    snapshot = relationship("MarketSnapshot", back_populates="decisions")
    orders = relationship("Order", back_populates="decision")


class Order(Base):
    __tablename__ = "orders"

    id = Column(Integer, primary_key=True, autoincrement=True)
    client_order_id = Column(Text, nullable=False, unique=True)
    broker_order_id = Column(Text, unique=True)
    decision_id = Column(Integer, ForeignKey("decisions.id"), nullable=False)
    ticker = Column(Text, nullable=False)
    side = Column(Text, nullable=False)
    order_type = Column(Text, nullable=False, default="market")
    qty = Column(Float, nullable=False)
    submitted_at = Column(Text, nullable=False)
    status = Column(Text, nullable=False, default="pending")
    error_detail = Column(Text)
    updated_at = Column(Text, nullable=False, default=_utcnow, onupdate=_utcnow)

    __table_args__ = (
        CheckConstraint("side IN ('buy','sell')", name="valid_side"),
    )

    decision = relationship("Decision", back_populates="orders")
    fills = relationship("Fill", back_populates="order")


class Fill(Base):
    __tablename__ = "fills"

    id = Column(Integer, primary_key=True, autoincrement=True)
    order_id = Column(Integer, ForeignKey("orders.id"), nullable=False)
    fill_qty = Column(Float, nullable=False)
    fill_price = Column(Float, nullable=False)
    slippage_bps = Column(Integer, nullable=False, default=0)
    effective_price = Column(Float, nullable=False)
    filled_at = Column(Text, nullable=False)
    broker_fill_id = Column(Text, unique=True)

    order = relationship("Order", back_populates="fills")


class Position(Base):
    __tablename__ = "positions"

    ticker = Column(Text, primary_key=True)
    qty = Column(Float, nullable=False)
    avg_entry_price = Column(Float, nullable=False)
    current_price = Column(Float)
    unrealized_pnl = Column(Float)
    last_updated = Column(Text, nullable=False)


class DailySnapshot(Base):
    __tablename__ = "daily_snapshots"

    id = Column(Integer, primary_key=True, autoincrement=True)
    snapshot_date = Column(Text, nullable=False, unique=True)
    portfolio_value = Column(Float, nullable=False)
    cash_balance = Column(Float, nullable=False)
    equity_value = Column(Float, nullable=False)
    daily_pnl = Column(Float, nullable=False)
    daily_pnl_pct = Column(Float, nullable=False)
    cumulative_pnl_pct = Column(Float, nullable=False)
    spy_close = Column(Float, nullable=False)
    spy_return_pct = Column(Float, nullable=False)
    trades_today = Column(Integer, nullable=False, default=0)
    circuit_breaker_hit = Column(Boolean, nullable=False, default=False)
    created_at = Column(Text, nullable=False, default=_utcnow)


class WeeklyPerformanceReport(Base):
    __tablename__ = "weekly_performance_reports"

    id = Column(Integer, primary_key=True, autoincrement=True)
    week_start = Column(Text, nullable=False)
    week_end = Column(Text, nullable=False)
    generated_at = Column(Text, nullable=False)
    total_trades = Column(Integer, nullable=False)
    winning_trades = Column(Integer, nullable=False)
    losing_trades = Column(Integer, nullable=False)
    win_rate_pct = Column(Float, nullable=False)
    gross_pnl = Column(Float, nullable=False)
    net_pnl = Column(Float, nullable=False)
    max_drawdown_pct = Column(Float, nullable=False)
    portfolio_return_pct = Column(Float, nullable=False)
    spy_return_pct = Column(Float, nullable=False)
    alpha = Column(Float, nullable=False)
    sharpe_ratio = Column(Float)
    report_text = Column(Text, nullable=False)
    emailed = Column(Boolean, nullable=False, default=False)

    suggestions = relationship("AnalystSuggestion", back_populates="report")


class AnalystSuggestion(Base):
    __tablename__ = "analyst_suggestions"
    __table_args__ = (
        CheckConstraint("priority BETWEEN 1 AND 5", name="valid_priority"),
        CheckConstraint(
            "status IN ('pending','approved','rejected','applied')",
            name="valid_status",
        ),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    report_id = Column(Integer, ForeignKey("weekly_performance_reports.id"), nullable=False)
    suggestion = Column(Text, nullable=False)
    evidence = Column(Text, nullable=False)
    expected_effect = Column(Text, nullable=False)
    priority = Column(Integer, nullable=False)
    status = Column(Text, nullable=False, default="pending")
    approved_by = Column(Text)
    approved_at = Column(Text)
    applied_at = Column(Text)
    created_at = Column(Text, nullable=False, default=_utcnow)

    report = relationship("WeeklyPerformanceReport", back_populates="suggestions")
