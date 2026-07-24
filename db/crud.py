"""Shared read/lookup helpers used by both services and tools.

Kept separate from services/*_engine.py: these are dumb queries with no
business rules attached, so they're safe to reuse anywhere without dragging
in oversell guards, GST math, etc.
"""
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from db.models import Bill, Khata, Preference, Product


def find_product(session: Session, query: str) -> Product | None:
    """Grounding lookup: resolve a shopkeeper's free-text name to a real
    product row. Never guess a price -- if nothing matches, return None and
    let the caller ask the model to clarify or offer to create a new SKU.
    """
    query = query.strip()
    if not query:
        return None

    exact = session.execute(
        select(Product).where(Product.sku == query)
    ).scalar_one_or_none()
    if exact:
        return exact

    like = f"%{query.lower()}%"
    matches = session.execute(
        select(Product).where(Product.name.ilike(like))
    ).scalars().all()

    if not matches:
        return None
    if len(matches) == 1:
        return matches[0]
    # Multiple fuzzy matches -- prefer the shortest name (closest to an exact
    # match) but the caller (a tool) surfaces the ambiguity to the model
    # rather than silently guessing when the match is weak.
    matches.sort(key=lambda p: len(p.name))
    return matches[0]


def search_products(session: Session, query: str, limit: int = 5) -> list[Product]:
    like = f"%{query.strip().lower()}%"
    return list(
        session.execute(
            select(Product).where(Product.name.ilike(like)).limit(limit)
        ).scalars()
    )


def get_or_create_khata(session: Session, customer: str) -> Khata:
    customer = customer.strip()
    khata = session.execute(
        select(Khata).where(Khata.customer == customer)
    ).scalar_one_or_none()
    if khata is None:
        khata = Khata(customer=customer, balance_paise=0)
        session.add(khata)
        session.flush()
    return khata


def get_khata(session: Session, customer: str) -> Khata | None:
    return session.execute(
        select(Khata).where(Khata.customer == customer.strip())
    ).scalar_one_or_none()


def finalized_bills_between(session: Session, start: datetime, end: datetime) -> list[Bill]:
    """Finalized bills in [start, end) by finalized_at -- the shared basis for
    every report and the analysis deck. Drafts/cancelled bills never had
    finalized_at set, so they're excluded by construction."""
    return list(
        session.execute(
            select(Bill).where(
                Bill.status == "finalized",
                Bill.finalized_at >= start,
                Bill.finalized_at < end,
            )
        ).scalars()
    )


def get_or_create_preferences(session: Session) -> Preference:
    pref = session.get(Preference, 1)
    if pref is None:
        pref = Preference(id=1)
        session.add(pref)
        session.flush()
    return pref
