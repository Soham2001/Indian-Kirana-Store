"""Owner preference tools -- the store's cross-session memory.

These write to the same Preference row that prompts/system_prompt.py reads
on every turn, so a preference set here is visible immediately, in this
chat, the next chat, and after a restart -- there's nothing else to sync.
"""
from pydantic_ai import RunContext

from agent_deps import AgentDeps
from services import memory


def set_preference(ctx: RunContext[AgentDeps], key: str, value: str) -> dict:
    """Remember a standing preference, e.g. set_preference("default_payment",
    "upi") or set_preference("preferred_atta", "Aashirvaad Atta 5kg"). Known
    keys: shop_name, gstin, address, default_payment, preferred_atta (other
    keys are remembered too). Persists across restarts and /new.
    """
    return memory.set_preference(ctx.deps.session, key, value)


def get_preferences(ctx: RunContext[AgentDeps], keys: list[str] | None = None) -> dict:
    """All remembered owner preferences, or only the given keys (e.g.
    ["default_payment"])."""
    prefs = memory.get_preferences(ctx.deps.session)
    if keys:
        return {k: v for k, v in prefs.items() if k in keys}
    return prefs
