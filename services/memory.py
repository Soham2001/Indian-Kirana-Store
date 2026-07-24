"""Owner preferences -- the store's durable memory.

This is deliberately NOT part of the conversation. It's read fresh from the
DB on every single agent turn (see prompts/system_prompt.py), so it survives
a bot restart and a Telegram /new chat exactly the same way -- there is no
in-memory cache to go stale or reset.
"""
import json

from sqlalchemy.orm import Session

from db.crud import find_product, get_or_create_preferences

FIXED_KEYS = {"shop_name", "gstin", "address", "default_payment"}
ATTA_ALIASES = {"preferred_atta", "default_atta", "atta"}


def set_preference(session: Session, key: str, value: str) -> dict:
    pref = get_or_create_preferences(session)
    key = key.strip().lower().replace(" ", "_")

    if key in FIXED_KEYS:
        setattr(pref, key, value)
    elif key in ATTA_ALIASES:
        product = find_product(session, value)
        if product is None:
            raise ValueError(f"No product matching '{value}' to set as preferred atta.")
        pref.preferred_atta_product_id = product.id
    else:
        custom = json.loads(pref.custom_json) if pref.custom_json else {}
        custom[key] = value
        pref.custom_json = json.dumps(custom)

    session.flush()
    return get_preferences(session)


def get_preferences(session: Session) -> dict:
    pref = get_or_create_preferences(session)
    data = {
        "shop_name": pref.shop_name,
        "gstin": pref.gstin,
        "address": pref.address,
        "default_payment": pref.default_payment,
        "preferred_atta": None,
    }
    if pref.preferred_atta_product_id:
        from db.models import Product

        product = session.get(Product, pref.preferred_atta_product_id)
        data["preferred_atta"] = product.name if product else None

    if pref.custom_json:
        data.update(json.loads(pref.custom_json))

    return {k: v for k, v in data.items() if v is not None}


def as_prompt_block(session: Session) -> str:
    prefs = get_preferences(session)
    if not prefs:
        return "No owner preferences set yet."
    lines = [f"- {k}: {v}" for k, v in prefs.items()]
    return "\n".join(lines)
