"""
Anthropic API wrapper with retry-once logic for malformed responses.
"""
import json
import logging
import time

import anthropic

from backend.config import settings
from backend.signal.schema import SignalResponse

logger = logging.getLogger(__name__)

_client: anthropic.Anthropic | None = None


def _get_client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        _client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
    return _client


def _extract_json(text: str) -> str:
    """Strip markdown fences and extract the first JSON object."""
    # Remove ```json ... ``` or ``` ... ``` wrappers
    stripped = text.strip()
    if stripped.startswith("```"):
        lines = stripped.split("\n")
        # drop first and last fence lines
        inner = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:])
        stripped = inner.strip()

    start = stripped.find("{")
    end = stripped.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("No JSON object found in response")
    return stripped[start : end + 1]


def _parse_signal(text: str) -> SignalResponse:
    raw_json = _extract_json(text)
    data = json.loads(raw_json)
    return SignalResponse(**data)


def call_claude(
    system_prompt: str,
    user_message: str,
) -> tuple[SignalResponse | None, str, str | None, bool]:
    """
    Call Claude and return (signal, raw_response, parse_error, retry_attempted).
    On parse failure: retries once with a correction prompt.
    """
    client = _get_client()
    retry_attempted = False
    raw_response = ""

    for attempt in range(2):
        if attempt == 1:
            retry_attempted = True
            user_message = (
                "CORRECTION REQUIRED: Your previous response was not valid JSON. "
                "Respond with ONLY the raw JSON object, nothing else.\n\n"
                + user_message
            )

        try:
            response = client.messages.create(
                model=settings.claude_model,
                max_tokens=256,
                timeout=settings.claude_timeout,
                system=system_prompt,
                messages=[{"role": "user", "content": user_message}],
            )
            raw_response = response.content[0].text
            signal = _parse_signal(raw_response)
            return signal, raw_response, None, retry_attempted

        except anthropic.APIConnectionError as e:
            logger.warning("Claude connection error (attempt %d): %s", attempt + 1, e)
            if attempt == 0:
                time.sleep(5)
                continue
            return None, raw_response, f"API_CONNECTION_ERROR: {e}", retry_attempted

        except anthropic.RateLimitError as e:
            wait = int(getattr(e, "retry_after", 60) or 60)
            logger.warning("Claude rate limited, waiting %ds", wait)
            time.sleep(wait)
            if attempt == 0:
                continue
            return None, raw_response, f"RATE_LIMIT: {e}", retry_attempted

        except anthropic.APIStatusError as e:
            logger.error("Claude API status error: %s", e)
            return None, raw_response, f"API_STATUS_ERROR: {e}", retry_attempted

        except (ValueError, json.JSONDecodeError, Exception) as e:
            if attempt == 0:
                logger.warning("Claude parse error on attempt 1: %s — retrying", e)
                continue
            parse_err = f"SCHEMA_VALIDATION_FAILED: {e}"
            logger.error("Claude parse error after retry: %s", parse_err)
            return None, raw_response, parse_err, retry_attempted

    return None, raw_response, "MAX_RETRIES_EXCEEDED", retry_attempted
