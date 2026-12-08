"""The single PydanticAI Agent that runs the whole store.

This is the entire control loop: the model reasons over the owner's message,
decides which tool(s) to call (in what order, how many), we execute them and
feed results back, and it keeps going until it has a final answer. There is
no intent router in front of this -- every capability in tools/ is exposed
as a real tool and the model composes them itself.
"""
import functools
import logging
import os
import time

from pydantic_ai import Agent
from pydantic_ai.models.fallback import FallbackModel
from pydantic_ai.models.huggingface import HuggingFaceModel
from pydantic_ai.providers.huggingface import HuggingFaceProvider
from pydantic_ai.settings import ModelSettings
from pydantic_ai.tools import Tool

from agent_deps import AgentDeps
from config import AGENT_FALLBACK_MODELS, AGENT_MODEL
from tools.analytics import generate_sales_ppt
from tools.billing import (
    add_item,
    cancel_bill,
    change_quantity,
    finalize_bill,
    get_bill,
    get_open_bill,
    quick_bill,
    remove_item,
    start_bill,
)
from tools.inventory import get_stock, low_stock, receive_stock
from tools.invoice import generate_invoice_pdf
from tools.khata import credit_customer, customer_balance, customer_history, record_payment
from tools.preferences import get_preferences, set_preference
from tools.products import create_product, get_product, list_products, update_price
from tools.reports import daily_summary, gst_report, sales_by_payment, top_products, weekly_summary

ALL_TOOLS = [
    # Inventory
    get_product,
    list_products,
    create_product,
    update_price,
    receive_stock,
    get_stock,
    low_stock,
    # Billing
    quick_bill,
    start_bill,
    get_bill,
    get_open_bill,
    add_item,
    remove_item,
    change_quantity,
    finalize_bill,
    cancel_bill,
    # Khata
    credit_customer,
    record_payment,
    customer_balance,
    customer_history,
    # Reports
    daily_summary,
    weekly_summary,
    top_products,
    sales_by_payment,
    gst_report,
    # Documents
    generate_invoice_pdf,
    generate_sales_ppt,
    # Memory
    set_preference,
    get_preferences,
]

logger = logging.getLogger("supermarket-agent")
tool_logger = logging.getLogger("supermarket-agent.tools")


def _log_calls(fn):
    """Wrap a tool so its call/result/failure is logged, tagged by tool name
    and chat_id, distinct from framework noise on the same stream."""
    name = fn.__name__

    @functools.wraps(fn)
    def wrapper(ctx, *args, **kwargs):
        chat_id = getattr(ctx.deps, "chat_id", "?")
        call_desc = ", ".join([*(repr(a) for a in args), *(f"{k}={v!r}" for k, v in kwargs.items())])
        # ASCII-only markers: the Windows console codepage raises on non-ASCII.
        tool_logger.info("===> [TOOL] %s(%s)  (chat %s)", name, call_desc, chat_id)
        start = time.monotonic()
        try:
            result = fn(ctx, *args, **kwargs)
        except Exception as exc:
            tool_logger.info(
                "*** [TOOL] %s FAILED (%.2fs): %s", name, time.monotonic() - start, exc
            )
            raise
        summary = repr(result)
        if len(summary) > 200:
            summary = summary[:200] + "...(truncated)"
        tool_logger.info("<=== [TOOL] %s OK (%.2fs): %s", name, time.monotonic() - start, summary)
        return result

    return wrapper


def _resolve_model(model_str: str):
    """HuggingFace needs an explicit backend (provider_name) that a bare
    "provider:model" string can't carry, so build its Model directly ("auto"
    picks a backend). Every other provider works as the plain string."""
    if model_str.startswith("huggingface:"):
        _, model_name = model_str.split(":", 1)
        return HuggingFaceModel(model_name, provider=HuggingFaceProvider(provider_name="auto"))
    return model_str


# Per-provider API-key env var(s); a fallback entry with no key set is skipped
# so it can't crash chain construction at startup.
_PROVIDER_KEY_ENV = {
    "groq": ("GROQ_API_KEY",),
    "google": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    "openrouter": ("OPENROUTER_API_KEY",),
    "huggingface": ("HF_TOKEN",),
    "cerebras": ("CEREBRAS_API_KEY",),
    "openai": ("OPENAI_API_KEY",),
}


def _has_key(model_str: str) -> bool:
    provider = model_str.split(":", 1)[0]
    env_vars = _PROVIDER_KEY_ENV.get(provider)
    # Unknown provider -> don't second-guess it; let pydantic-ai handle it.
    return env_vars is None or any(os.getenv(v) for v in env_vars)


def _build_model(primary: str, fallbacks: list[str]):
    """Primary first, then any fallbacks, wrapped in a FallbackModel that
    auto-advances on a provider-side failure (ModelAPIError: rate limit,
    payment, invalid request). Duplicates and keyless providers are dropped."""
    chain: list = []
    seen: set[str] = set()
    for model_str in [primary, *fallbacks]:
        if model_str in seen:
            continue
        if not _has_key(model_str):
            logger.warning("Skipping fallback model %s -- its provider API key is not set.", model_str)
            continue
        seen.add(model_str)
        chain.append(_resolve_model(model_str))

    if not chain:  # nothing had a key -- let the primary raise its own clear error
        return _resolve_model(primary)
    if len(chain) == 1:
        return chain[0]
    return FallbackModel(*chain)


# Per-request deadline. Without one, FallbackModel is useless against a
# provider that is merely SLOW rather than broken: it only advances on an
# error, so a model taking 70s to answer successfully is still a success and
# the chain never moves. That is exactly what a drained Gemini free-tier
# bucket does -- it throttles instead of refusing, and one Telegram message
# costs several model round-trips, so the owner waits minutes.
#
# With a deadline, a stalled request becomes a ModelHTTPError (504
# DEADLINE_EXCEEDED), which IS a ModelAPIError, so FallbackModel advances to
# the next entry. Keep this >= 10s: Google rejects anything shorter outright
# with 400 "Manually set deadline 5s is too short. Minimum allowed deadline
# is 10s.", which would break every request instead of capping it.
REQUEST_TIMEOUT_SECONDS = 20

# sequential=True: tool calls in a turn share one non-thread-safe sqlite3
# connection, and each add_item needs the previous one's totals to be current.
store_agent = Agent(
    _build_model(AGENT_MODEL, AGENT_FALLBACK_MODELS),
    deps_type=AgentDeps,
    tools=[Tool(_log_calls(fn), sequential=True) for fn in ALL_TOOLS],
    retries=4,
    model_settings=ModelSettings(timeout=REQUEST_TIMEOUT_SECONDS),
)
