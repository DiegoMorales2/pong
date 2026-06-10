"""Unit tests for signal schema parsing and validation."""
import json
import pytest
from pydantic import ValidationError

from backend.signal.schema import SignalResponse
from backend.signal.claude_client import _extract_json, _parse_signal


def test_valid_buy_parses():
    s = SignalResponse(action="buy", ticker="AAPL", confidence=0.8, reasoning="RSI oversold")
    assert s.action == "buy"
    assert s.ticker == "AAPL"


def test_valid_sell_parses():
    s = SignalResponse(action="sell", ticker="SPY", confidence=0.6, reasoning="MACD bearish cross")
    assert s.action == "sell"


def test_valid_hold_parses():
    s = SignalResponse(action="hold", ticker="NVDA", confidence=0.3, reasoning="No clear signal")
    assert s.action == "hold"


def test_invalid_action_raises():
    with pytest.raises(ValidationError):
        SignalResponse(action="short", ticker="AAPL", confidence=0.5, reasoning="test")


def test_confidence_above_1_raises():
    with pytest.raises(ValidationError):
        SignalResponse(action="buy", ticker="AAPL", confidence=1.1, reasoning="test")


def test_confidence_below_0_raises():
    with pytest.raises(ValidationError):
        SignalResponse(action="buy", ticker="AAPL", confidence=-0.1, reasoning="test")


def test_confidence_exactly_0_allowed():
    s = SignalResponse(action="hold", ticker="SPY", confidence=0.0, reasoning="uncertain")
    assert s.confidence == 0.0


def test_confidence_exactly_1_allowed():
    s = SignalResponse(action="buy", ticker="SPY", confidence=1.0, reasoning="very confident")
    assert s.confidence == 1.0


def test_reasoning_too_long_raises():
    with pytest.raises(ValidationError):
        SignalResponse(action="buy", ticker="AAPL", confidence=0.5, reasoning="x" * 301)


def test_reasoning_exactly_300_allowed():
    s = SignalResponse(action="buy", ticker="AAPL", confidence=0.5, reasoning="x" * 300)
    assert len(s.reasoning) == 300


def test_empty_ticker_raises():
    with pytest.raises(ValidationError):
        SignalResponse(action="buy", ticker="", confidence=0.5, reasoning="test")


def test_ticker_normalized_to_uppercase():
    s = SignalResponse(action="buy", ticker="aapl", confidence=0.5, reasoning="test")
    assert s.ticker == "AAPL"


def test_ticker_with_whitespace_stripped():
    s = SignalResponse(action="buy", ticker=" SPY ", confidence=0.5, reasoning="test")
    assert s.ticker == "SPY"


def test_extra_json_fields_ignored():
    # Pydantic should accept extra fields without raising
    s = SignalResponse(action="buy", ticker="SPY", confidence=0.7, reasoning="test", extra_field="ignored")
    assert s.ticker == "SPY"


def test_markdown_wrapped_json_extracted():
    raw = '```json\n{"action": "buy", "ticker": "AAPL", "confidence": 0.8, "reasoning": "RSI low"}\n```'
    extracted = _extract_json(raw)
    parsed = json.loads(extracted)
    assert parsed["action"] == "buy"


def test_plain_json_extracted():
    raw = '{"action": "hold", "ticker": "SPY", "confidence": 0.3, "reasoning": "No signal"}'
    extracted = _extract_json(raw)
    parsed = json.loads(extracted)
    assert parsed["action"] == "hold"


def test_json_with_surrounding_text_extracted():
    raw = 'Here is my analysis: {"action": "sell", "ticker": "QQQ", "confidence": 0.6, "reasoning": "Bearish"} Thank you.'
    extracted = _extract_json(raw)
    parsed = json.loads(extracted)
    assert parsed["action"] == "sell"


def test_no_json_raises():
    with pytest.raises(ValueError, match="No JSON object found"):
        _extract_json("This response has no JSON object at all.")


def test_parse_signal_full_round_trip():
    raw = '{"action": "buy", "ticker": "msft", "confidence": 0.75, "reasoning": "EMA crossover"}'
    signal = _parse_signal(raw)
    assert signal.action == "buy"
    assert signal.ticker == "MSFT"  # normalized
    assert signal.confidence == 0.75
