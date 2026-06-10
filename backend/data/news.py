"""
Fetch recent news headlines from Alpaca's news endpoint.
Degrades gracefully: returns [] + news_ok=False on any failure.
"""
import asyncio
import json
import logging
import time
from datetime import datetime, timedelta, timezone

from alpaca.data.historical import NewsClient
from alpaca.data.requests import NewsRequest

from backend.config import settings

logger = logging.getLogger(__name__)

_news_client: NewsClient | None = None


def _get_news_client() -> NewsClient:
    global _news_client
    if _news_client is None:
        _news_client = NewsClient(
            api_key=settings.alpaca_paper_api_key,
            secret_key=settings.alpaca_paper_secret_key,
        )
    return _news_client


def fetch_news(ticker: str, max_headlines: int = 5) -> tuple[list[dict], bool]:
    """
    Returns (headlines, ok). headlines is a list of {title, source, published_at}.
    ok=False indicates a failure that should be logged in pipeline_run.
    """
    if not settings.alpaca_paper_api_key:
        return [], False

    backoff = [2, 4, 8]
    client = _get_news_client()
    start = datetime.now(timezone.utc) - timedelta(hours=24)

    for attempt, wait in enumerate([0] + backoff, start=1):
        if wait:
            time.sleep(wait)
        try:
            req = NewsRequest(
                symbols=ticker,
                start=start,
                limit=max_headlines,
            )
            news = client.get_news(req)
            articles = getattr(news, "news", []) or []
            headlines = [
                {
                    "title": a.headline,
                    "source": getattr(a, "source", ""),
                    "published_at": a.created_at.isoformat() if a.created_at else "",
                }
                for a in articles[:max_headlines]
            ]
            return headlines, True

        except Exception as e:
            status = getattr(e, "status_code", None)
            if status == 429 and attempt <= len(backoff):
                logger.warning("News rate-limited for %s, retrying in %ds", ticker, backoff[attempt - 1])
                continue
            logger.warning("News fetch failed for %s (attempt %d): %s", ticker, attempt, e)
            if attempt > len(backoff):
                break

    return [], False
