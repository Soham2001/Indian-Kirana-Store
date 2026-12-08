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


def _parse_owner_user_ids(raw: str) -> frozenset[int]:
    """Parse OWNER_USER_IDS, refusing anything that isn't a numeric user ID.

    Telegram *user* IDs, deliberately -- not usernames, which can be changed or
    taken over, and not chat IDs, which can name a group where anyone in it
    could then drive the till.
    """
    ids: set[int] = set()
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            ids.add(int(part))
        except ValueError:
            raise SystemExit(
                f"OWNER_USER_IDS contains {part!r}, which is not a numeric Telegram "
                "user ID. It must be a comma-separated list of user IDs, e.g. "
                "OWNER_USER_IDS=123456789,987654321 -- see .env.example."
            ) from None
    return frozenset(ids)


# Telegram user IDs allowed to use the bot at all. Comma-separated, so adding a
# family member or a helper at the counter -- normal in a kirana -- is a config
# change rather than a code change. Emptiness is NOT tolerated: app.py refuses
# to start without it, the same way it does for a missing token, so a config
# slip can never leave the till open to whoever finds the bot.
OWNER_USER_IDS = _parse_owner_user_ids(os.getenv("OWNER_USER_IDS", ""))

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
