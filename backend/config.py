from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import field_validator
import json


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Alpaca
    alpaca_paper_api_key: str = ""
    alpaca_paper_secret_key: str = ""
    alpaca_base_url: str = "https://paper-api.alpaca.markets"

    # Anthropic
    anthropic_api_key: str = ""
    claude_model: str = "claude-sonnet-4-6"
    claude_timeout: float = 20.0
    claude_max_concurrent: int = 3

    # Email
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    alert_email_to: str = ""

    # App
    dry_run: bool = False
    database_url: str = "sqlite:///./trading.db"
    log_level: str = "INFO"
    testing: bool = False


settings = Settings()
