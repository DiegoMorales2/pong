"""
Integration tests against the live Alpaca paper API.
Skipped unless INTEGRATION_TESTS=true is set in the environment.
Requires valid ALPACA_PAPER_API_KEY and ALPACA_PAPER_SECRET_KEY in .env.
"""
import os
import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("INTEGRATION_TESTS") != "true",
    reason="Set INTEGRATION_TESTS=true to run integration tests",
)


def test_get_account_returns_valid_structure():
    from alpaca.trading.client import TradingClient
    from backend.config import settings

    client = TradingClient(
        api_key=settings.alpaca_paper_api_key,
        secret_key=settings.alpaca_paper_secret_key,
        paper=True,
    )
    account = client.get_account()
    assert float(account.portfolio_value) > 0
    assert float(account.cash) >= 0


def test_fetch_bars_returns_data_for_all_tickers():
    from backend.data.market_data import fetch_15min_bars

    tickers = ["SPY", "QQQ", "AAPL"]
    for ticker in tickers:
        bars = fetch_15min_bars(ticker)
        assert not bars.empty, f"No bars returned for {ticker}"
        assert "close" in bars.columns
        assert len(bars) > 0


def test_fetch_bars_returns_correct_columns():
    from backend.data.market_data import fetch_15min_bars

    bars = fetch_15min_bars("SPY")
    assert not bars.empty
    for col in ["timestamp", "open", "high", "low", "close", "volume"]:
        assert col in bars.columns, f"Missing column: {col}"


def test_submit_and_cancel_paper_order():
    """Submit a tiny market buy order then immediately cancel it."""
    from alpaca.trading.client import TradingClient
    from alpaca.trading.enums import OrderSide, TimeInForce
    from alpaca.trading.requests import MarketOrderRequest
    from uuid import uuid4
    from backend.config import settings

    client = TradingClient(
        api_key=settings.alpaca_paper_api_key,
        secret_key=settings.alpaca_paper_secret_key,
        paper=True,
    )

    client_order_id = f"test-cancel-{uuid4().hex[:8]}"
    req = MarketOrderRequest(
        symbol="SPY",
        qty=0.01,
        side=OrderSide.BUY,
        time_in_force=TimeInForce.DAY,
        client_order_id=client_order_id,
    )
    order = client.submit_order(req)
    assert order.id is not None

    # Cancel immediately
    client.cancel_order_by_id(str(order.id))


def test_news_fetch_within_rate_limits():
    from backend.data.news import fetch_news

    headlines, ok = fetch_news("AAPL", max_headlines=3)
    # Either succeeds with list or fails gracefully with empty list
    assert isinstance(headlines, list)
    assert isinstance(ok, bool)
