"""Stock-in and stock-query tools."""
from decimal import Decimal

from pydantic_ai import ModelRetry, RunContext

from agent_deps import AgentDeps
from db.crud import find_product
from services.gst import paise_from_rupees, rupees
from services.stock_engine import increment_stock
from tools.products import resolve_product


def receive_stock(
    ctx: RunContext[AgentDeps],
    product_query: str,
    qty: float,
    cost_price: float | None = None,
    selling_price: float | None = None,
) -> dict:
    """Record incoming stock for an existing product. cost_price/selling_price
    (rupees, not paise) are optional and update the product's price going
    forward. Raises if the product doesn't exist -- use create_product for a
    genuinely new SKU.
    """
    product = resolve_product(ctx.deps.session, product_query)
    if qty <= 0:
        raise ModelRetry("qty must be positive.")

    # str() first: Decimal(2.5) carries float's binary-representation noise,
    # Decimal(str(2.5)) doesn't. Same conversion billing_engine does at its own
    # float boundary -- stock_qty is Numeric, so handing it a raw float makes
    # SQLAlchemy evaluate Decimal + float and raise TypeError.
    increment_stock(ctx.deps.session, product.id, Decimal(str(qty)))
    if cost_price is not None:
        product.cost_price_paise = paise_from_rupees(cost_price)
    if selling_price is not None:
        product.selling_price_paise = paise_from_rupees(selling_price)
    ctx.deps.session.flush()

    return {
        "product": product.name,
        "received": qty,
        "new_stock": float(product.stock_qty),
        "cost_price": rupees(product.cost_price_paise),
        "selling_price": rupees(product.selling_price_paise),
    }


def get_stock(ctx: RunContext[AgentDeps], product_query: str) -> dict:
    """How much of a product is currently in stock."""
    product = find_product(ctx.deps.session, product_query)
    if product is None:
        return {"found": False, "message": f"No product matches '{product_query}'."}
    return {
        "found": True,
        "product": product.name,
        "stock": float(product.stock_qty),
        "unit": product.unit,
        "reorder_level": float(product.reorder_level),
    }


def low_stock(ctx: RunContext[AgentDeps], limit: int | None = None) -> dict:
    """Products at or below their reorder level (what's running low).
    Optionally cap how many to return."""
    from sqlalchemy import select

    from db.models import Product

    query = select(Product).where(Product.stock_qty <= Product.reorder_level)
    if limit is not None:
        query = query.limit(limit)
    rows = ctx.deps.session.execute(query).scalars().all()

    return {
        "count": len(rows),
        "items": [
            {
                "product": p.name,
                "stock": float(p.stock_qty),
                "reorder_level": float(p.reorder_level),
                "unit": p.unit,
            }
            for p in rows
        ],
    }
