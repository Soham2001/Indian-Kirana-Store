"""Environment-driven configuration. No secrets hardcoded."""
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)

DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{DATA_DIR / 'store.db'}")

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")

# PydanticAI model string "<provider>:<model>" -- switching provider is just
# this env var (openai/groq/google/openrouter/huggingface/cerebras supported;
# HuggingFace needs the extra plumbing in agent.py's _resolve_model). See
# .env.example for the per-provider model list and required keys.
AGENT_MODEL = os.getenv("AGENT_MODEL", "groq:llama-3.3-70b-versatile")

if ":" not in AGENT_MODEL:
    raise SystemExit(
        f"AGENT_MODEL={AGENT_MODEL!r} is missing its provider prefix. It must be "
        "\"<provider>:<model>\", e.g. \"groq:llama-3.3-70b-versatile\" or "
        "\"google:gemini-3.5-flash\" -- see .env.example for more."
    )

# Optional comma-separated fallback chain (same "<provider>:<model>" form),
# tried in order when AGENT_MODEL fails with a ModelAPIError. Empty = disabled.
AGENT_FALLBACK_MODELS = [
    m.strip() for m in os.getenv("AGENT_FALLBACK_MODELS", "").split(",") if m.strip()
]

INVOICE_DIR = BASE_DIR / "generated" / "invoices"
REPORT_DIR = BASE_DIR / "generated" / "reports"
INVOICE_DIR.mkdir(parents=True, exist_ok=True)
REPORT_DIR.mkdir(parents=True, exist_ok=True)
