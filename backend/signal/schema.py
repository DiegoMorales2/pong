from typing import Literal
from pydantic import BaseModel, Field, field_validator


class SignalResponse(BaseModel):
    action: Literal["buy", "sell", "hold"]
    ticker: str = Field(min_length=1, max_length=10)
    confidence: float = Field(ge=0.0, le=1.0)
    reasoning: str = Field(min_length=1, max_length=300)

    @field_validator("ticker")
    @classmethod
    def normalize_ticker(cls, v: str) -> str:
        return v.upper().strip()
