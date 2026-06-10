"""
End-to-end dry-run test: one full decision cycle, no orders submitted.
Skipped unless INTEGRATION_TESTS=true.
"""
import os
import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("INTEGRATION_TESTS") != "true",
    reason="Set INTEGRATION_TESTS=true to run integration tests",
)


@pytest.mark.asyncio
async def test_full_decision_cycle_dry_run():
    os.environ["DRY_RUN"] = "true"

    from backend.database import Base, engine, SessionLocal
    from backend.models import Config, Decision, MarketSnapshot, Order, PipelineRun
    from backend.data.pipeline import run_pipeline
    from backend.signal.signal_engine import run_signal_engine
    import asyncio

    # Fresh test DB
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        if not db.query(Config).first():
            db.add(Config())
            db.commit()

    # Run pipeline
    pipeline_run = await asyncio.to_thread(run_pipeline)
    assert pipeline_run.id is not None

    with SessionLocal() as db:
        snapshots = db.query(MarketSnapshot).filter(
            MarketSnapshot.pipeline_run_id == pipeline_run.id
        ).all()

    assert len(snapshots) == 7, f"Expected 7 snapshots, got {len(snapshots)}"

    # Run signal engine
    decisions = await run_signal_engine(pipeline_run)

    assert len(decisions) <= 7

    for d in decisions:
        assert d.prompt_sent is not None and len(d.prompt_sent) > 0
        assert d.raw_response is not None  # may be empty string if API call fails
        if d.action in ("buy", "sell"):
            assert d.risk_approved is not None, f"risk_approved should not be None for {d.ticker}"

    # No orders in dry run mode
    with SessionLocal() as db:
        orders = db.query(Order).all()
        # dry_run orders have status="dry_run", not "filled"
        real_orders = [o for o in orders if o.status == "submitted"]
        assert len(real_orders) == 0
