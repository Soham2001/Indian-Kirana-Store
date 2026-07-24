"""Product catalogue tools: grounding lookups and price/catalogue edits.

Every other tool module that needs "what does this product cost / what's its
GST slab / how much is in stock" goes through get_product here rather than
letting the model recall a number from earlier in the conversation -- prices
and stock can move between messages.
"""
from pydantic_ai import ModelRetry, RunContext
from sqlalchemy.orm import Session

from agent_deps import AgentDeps
from db.crud import find_product, search_products
from db.models import Product
from services.gst import paise_from_rupees, rupees


def resolve_product(session: Session, query: str) -> Product:
    """Shared "resolve free text to exactly one product, or refuse" used by
    every tool that mutates based on a product name (add_item, receive_stock,
    update_price) -- so ambiguity (e.g. "atta" matching both loose atta and
    Aashirvaad 5kg) always surfaces as a question, never a silent guess.
    """
    candidates = search_products(session, query, limit=5)
    if len(candidates) > 1:
        names = ", ".join(p.name for p in candidates)
        raise ModelRetry(
            f"'{query}' matches multiple products ({names}) -- ask the owner which one they mean."
        )
    if len(candidates) == 1:
        return candidates[0]

    exact = find_product(session, query)
    if exact is not None:
        return exact

    raise ModelRetry(
        f"No product matches '{query}'. If this is a new item, use create_product "
        "(needs HSN code, unit and GST slab) -- don't guess its price or tax slab."
    )


def _product_to_dict(p: Product) -> dict:
    return {
        "id": p.id,
        "name": p.name,
        "sku": p.sku,
        "hsn_code": p.hsn_code,
        "unit": p.unit,
        "is_loose": p.is_loose,
        "cost_price": rupees(p.cost_price_paise),
        "selling_price": rupees(p.selling_price_paise),
        "gst_percent": float(p.gst_percent),
        "stock": float(p.stock_qty),
        "reorder_level": float(p.reorder_level),
    }


def get_product(ctx: RunContext[AgentDeps], query: str) -> dict:
    """Look up a product by name or SKU -- source of truth for price, GST
    slab, HSN code and stock. If ambiguous, returns candidates; ask the
    owner to disambiguate rather than guessing.
    """
    exact = find_product(ctx.deps.session, query)
    candidates = search_products(ctx.deps.session, query, limit=5)

    if exact and len(candidates) <= 1:
        return {"found": True, "product": _product_to_dict(exact)}

    if len(candidates) > 1:
        return {
            "found": False,
            "ambiguous": True,
            "candidates": [_product_to_dict(p) for p in candidates],
            "message": f"Multiple products match '{query}' -- ask which one.",
        }

    if exact:
        return {"found": True, "product": _product_to_dict(exact)}

    return {"found": False, "ambiguous": False, "message": f"No product matches '{query}'."}


def list_products(ctx: RunContext[AgentDeps], limit: int | None = None) -> dict:
    """Full product catalogue (name, unit, price, stock) for broad questions
    like "what's in stock?". Use get_product/get_stock for a single item.
    """
    from sqlalchemy import select

    query = select(Product).order_by(Product.name)
    if limit is not None:
        query = query.limit(limit)
    rows = ctx.deps.session.execute(query).scalars().all()
    return {"count": len(rows), "products": [_product_to_dict(p) for p in rows]}


def create_product(
    ctx: RunContext[AgentDeps],
    name: str,
    hsn_code: str,
    unit: str,
    gst_percent: float,
    cost_price: float,
    selling_price: float,
    is_loose: bool = False,
    sku: str | None = None,
    reorder_level: float = 0,
    initial_stock: float = 0,
) -> dict:
    """Register a brand-new SKU. unit must be one of: kg, g, litre, ml,
    packet, dozen, piece. Prices are rupees, not paise. Refuses if
    selling_price < cost_price.
    """
    from db.models import UNITS

    if unit not in UNITS:
        raise ModelRetry(f"unit must be one of {UNITS}, got '{unit}'.")
    if selling_price < cost_price:
        raise ModelRetry(
            f"selling_price ({selling_price}) is below cost_price ({cost_price}); "
            "confirm the prices with the owner before creating this product."
        )

    product = Product(
        name=name,
        sku=sku,
        hsn_code=hsn_code,
        unit=unit,
        is_loose=is_loose,
        cost_price_paise=paise_from_rupees(cost_price),
        selling_price_paise=paise_from_rupees(selling_price),
        gst_percent=gst_percent,
        stock_qty=initial_stock,
        reorder_level=reorder_level,
    )
    ctx.deps.session.add(product)
    ctx.deps.session.flush()
    return {"created": True, "product": _product_to_dict(product)}


def update_price(
    ctx: RunContext[AgentDeps],
    product_query: str,
    cost_price: float | None = None,
    selling_price: float | None = None,
    allow_below_cost: bool = False,
) -> dict:
    """Update cost/selling price (rupees). Refuses selling_price below cost
    unless allow_below_cost=True, which requires the owner's explicit
    confirmation first.
    """
    product = resolve_product(ctx.deps.session, product_query)

    new_cost = paise_from_rupees(cost_price) if cost_price is not None else product.cost_price_paise
    new_selling = (
        paise_from_rupees(selling_price) if selling_price is not None else product.selling_price_paise
    )

    if selling_price is not None and new_selling < new_cost and not allow_below_cost:
        raise ModelRetry(
            f"New selling price {rupees(new_selling)} is below cost {rupees(new_cost)}. "
            "Confirm with the owner and retry with allow_below_cost=True if intended."
        )

    product.cost_price_paise = new_cost
    product.selling_price_paise = new_selling
    ctx.deps.session.flush()
    return {"updated": True, "product": _product_to_dict(product)}
