"""Stock mutation with the oversell guard.

The guard is one atomic `UPDATE ... WHERE stock_qty >= :qty`, not a Python
read-then-write -- so two finalize calls racing on the same product can't both
read "6 left" and oversell; SQLite serializes the writes and the second WHERE
re-checks against the first's committed row. This check lives only in the DB.
"""
from decimal import Decimal

from pydantic_ai import ModelRetry
from sqlalchemy import update
from sqlalchemy.orm import Session

from db.models import Product


class InsufficientStockError(ModelRetry):
    """Subclasses ModelRetry: raising this inside a tool is how pydantic-ai
    feeds the refusal back to the model (as a retry prompt) instead of
    crashing the run -- a plain Exception here would propagate out of
    agent.run() and take down the whole Telegram request.
    """

    def __init__(self, product_name: str, available: Decimal, requested: Decimal):
        self.product_name = product_name
        self.available = available
        self.requested = requested
        super().__init__(
            f"Only {available} of {product_name} in stock, {requested} requested."
        )


def decrement_stock(session: Session, product_id: int, qty: Decimal) -> None:
    result = session.execute(
        update(Product)
        .where(Product.id == product_id, Product.stock_qty >= qty)
        .values(stock_qty=Product.stock_qty - qty)
    )
    if result.rowcount != 1:
        product = session.get(Product, product_id)
        available = product.stock_qty if product else Decimal("0")
        name = product.name if product else f"product #{product_id}"
        raise InsufficientStockError(name, available, qty)


def increment_stock(session: Session, product_id: int, qty: Decimal) -> None:
    result = session.execute(
        update(Product)
        .where(Product.id == product_id)
        .values(stock_qty=Product.stock_qty + qty)
    )
    if result.rowcount != 1:
        raise ModelRetry(f"Product #{product_id} does not exist.")
