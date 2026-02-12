"""Configuration from environment."""
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


def _str(value: str | None) -> str:
    return (value or "").strip()


def _path(value: str | None, default: Path) -> Path:
    s = _str(value)
    return Path(s) if s else default


# Jira
JIRA_URL = _str(os.getenv("JIRA_URL"))
JIRA_EMAIL = _str(os.getenv("JIRA_EMAIL"))
JIRA_API_TOKEN = _str(os.getenv("JIRA_API_TOKEN"))
JIRA_JQL = _str(os.getenv("JIRA_JQL")) or "ORDER BY updated DESC"
JIRA_WEBHOOK_SECRET = _str(os.getenv("JIRA_WEBHOOK_SECRET"))

# OpenAI
OPENAI_API_KEY = _str(os.getenv("OPENAI_API_KEY"))
OPENAI_MODEL = _str(os.getenv("OPENAI_MODEL")) or "gpt-4o-mini"

# ChromaDB
CHROMA_PERSIST_DIR = _path(
    os.getenv("CHROMA_PERSIST_DIR"),
    Path(__file__).resolve().parent.parent / "data" / "chroma",
)
