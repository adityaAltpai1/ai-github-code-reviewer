"""Load and validate local configuration for the AI web agent."""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


DEFAULT_TARGET_APP_URL = "http://localhost:5173"
DEFAULT_CHROME_CDP_URL = "http://127.0.0.1:9222"
ENV_FILE = Path(__file__).resolve().parent / ".env"


@dataclass(frozen=True)
class Config:
    openrouter_api_key: str
    openrouter_model: str
    target_app_url: str
    chrome_cdp_url: str
    taskboard_email: str
    taskboard_password: str


class ConfigurationError(ValueError):
    """Raised when a required configuration value is missing or invalid."""


def load_config() -> Config:
    """Load settings from the agent's .env file and validate required values."""
    load_dotenv(ENV_FILE)

    api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
    model = os.getenv("OPENROUTER_MODEL", "").strip()
    target_url = os.getenv("TARGET_APP_URL", DEFAULT_TARGET_APP_URL).strip()
    chrome_cdp_url = os.getenv("CHROME_CDP_URL", DEFAULT_CHROME_CDP_URL).strip()
    taskboard_email = os.getenv("TASKBOARD_EMAIL", "").strip()
    taskboard_password = os.getenv("TASKBOARD_PASSWORD", "").strip()

    missing = []
    if not api_key:
        missing.append("OPENROUTER_API_KEY")
    if not model:
        missing.append("OPENROUTER_MODEL")
    if not taskboard_email:
        missing.append("TASKBOARD_EMAIL")
    if not taskboard_password:
        missing.append("TASKBOARD_PASSWORD")
    if missing:
        raise ConfigurationError(
            "Set the following required value(s) in ai-agent/.env: "
            + ", ".join(missing)
        )

    if not target_url:
        target_url = DEFAULT_TARGET_APP_URL
    if not chrome_cdp_url:
        chrome_cdp_url = DEFAULT_CHROME_CDP_URL

    return Config(
        openrouter_api_key=api_key,
        openrouter_model=model,
        target_app_url=target_url.rstrip("/"),
        chrome_cdp_url=chrome_cdp_url.rstrip("/"),
        taskboard_email=taskboard_email,
        taskboard_password=taskboard_password,
    )
