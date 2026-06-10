"""
Assemble and email the weekly performance + analyst report.
"""
import logging
from datetime import date, timedelta

from backend.analyst.analyst_engine import run_analyst
from backend.analyst.performance import compute_weekly_stats
from backend.database import SessionLocal
from backend.execution.notifier import send_email
from backend.models import AnalystSuggestion, Config, WeeklyPerformanceReport

logger = logging.getLogger(__name__)


def build_and_send_report() -> WeeklyPerformanceReport | None:
    today = date.today()
    week_end = today - timedelta(days=today.weekday() + 1)  # last Saturday
    week_start = week_end - timedelta(days=6)

    with SessionLocal() as db:
        stats = compute_weekly_stats(db, week_start, week_end)
        suggestions = run_analyst(stats)

        report_text = _render_report(stats, suggestions)

        report = WeeklyPerformanceReport(
            week_start=stats["week_start"],
            week_end=stats["week_end"],
            generated_at=_now(),
            total_trades=stats["total_trades"],
            winning_trades=stats["winning_trades"],
            losing_trades=stats["losing_trades"],
            win_rate_pct=stats["win_rate_pct"],
            gross_pnl=stats["gross_pnl"],
            net_pnl=stats["net_pnl"],
            max_drawdown_pct=stats["max_drawdown_pct"],
            portfolio_return_pct=stats["portfolio_return_pct"],
            spy_return_pct=stats["spy_return_pct"],
            alpha=stats["alpha"],
            sharpe_ratio=stats.get("sharpe_ratio"),
            report_text=report_text,
        )
        db.add(report)
        db.flush()

        for s in suggestions:
            db.add(
                AnalystSuggestion(
                    report_id=report.id,
                    suggestion=s.suggestion,
                    evidence=s.evidence,
                    expected_effect=s.expected_effect,
                    priority=s.priority,
                )
            )

        # Check kill criteria
        cfg = db.query(Config).first()
        if cfg:
            _check_kill_criteria(db, cfg, stats)

        db.commit()
        db.refresh(report)

    # Send email
    emailed = send_email(
        subject=f"Weekly Trading Report: {stats['week_start']} → {stats['week_end']}",
        body=report_text,
    )
    if emailed:
        with SessionLocal() as db:
            r = db.query(WeeklyPerformanceReport).filter(WeeklyPerformanceReport.id == report.id).first()
            if r:
                r.emailed = True
                db.commit()

    logger.info("Weekly report generated: %s (id=%d)", stats["week_start"], report.id)
    return report


def _render_report(stats: dict, suggestions: list) -> str:
    lines = [
        f"# Weekly Performance Report",
        f"**Period:** {stats['week_start']} → {stats['week_end']}",
        "",
        "## Performance Summary",
        f"- Total trades: {stats['total_trades']}",
        f"- Win rate: {stats['win_rate_pct']:.1f}%",
        f"- Gross P&L: ${stats['gross_pnl']:.2f}",
        f"- Portfolio return: {stats['portfolio_return_pct']:.2f}%",
        f"- SPY return: {stats['spy_return_pct']:.2f}%",
        f"- Alpha: {stats['alpha']:.2f}%",
        f"- Max drawdown: {stats['max_drawdown_pct']:.2f}%",
        "",
        "## Analyst Suggestions",
    ]
    if not suggestions:
        lines.append("No suggestions this week (insufficient data or no issues identified).")
    else:
        for i, s in enumerate(suggestions, 1):
            lines += [
                f"### {i}. [{s.priority}] {s.suggestion}",
                f"**Evidence:** {s.evidence}",
                f"**Expected effect:** {s.expected_effect}",
                "",
            ]
    return "\n".join(lines)


def _check_kill_criteria(db, cfg, stats: dict) -> None:
    from backend.models import DailySnapshot
    all_snaps = db.query(DailySnapshot).order_by(DailySnapshot.snapshot_date.asc()).all()
    if len(all_snaps) < cfg.underperform_threshold_days:
        return

    latest = all_snaps[-1]
    if latest.cumulative_pnl_pct - latest.spy_return_pct < cfg.underperform_threshold_pct:
        logger.warning("KILL CRITERIA MET: portfolio underperforms SPY after %d days", cfg.underperform_threshold_days)
        send_email(
            subject="REBUILD-OR-STOP SIGNAL — Kill criteria triggered",
            body=(
                f"After {cfg.underperform_threshold_days} days, the bot underperforms SPY.\n"
                f"Portfolio cumulative return: {latest.cumulative_pnl_pct * 100:.2f}%\n"
                f"SPY cumulative return: {latest.spy_return_pct * 100:.2f}%\n"
                "Consider reviewing the strategy before continuing."
            ),
        )


def _now() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
