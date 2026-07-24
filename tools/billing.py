"""Billing tools -- the core "cut a bill" surface.

Each tool here is thin: it resolves free-text (a product name, a bill item
to edit) and delegates the actual rules (oversell guard, GST split,
idempotent finalize) to services/billing_engine.py. None of that logic is
duplicated here or pushed into the system prompt.
"""
from pydantic import BaseModel

from pydantic_ai import ModelRetry, RunContext

from agent_deps import AgentDeps
from db.models import Bill, BillItem
from services import billing_engine
from services.gst import rupees
from tools.products import resolve_product


class QuickBillLine(BaseModel):
    """One line of a one-shot bill: a free-text product name and a quantity in
    that product's own unit (kg for loose, count for packeted)."""

    product_query: str
    qty: float


def _item_to_dict(item: BillItem) -> dict:
    return {
        "bill_item_id": item.id,
        "product": item.product_name_snapshot,
        "qty": float(item.qty),
        "unit": item.unit_snapshot,
        "unit_price": rupees(item.unit_price_paise),
        "gst_percent": float(item.gst_percent_snapshot),
        "line_subtotal": rupees(item.line_subtotal_paise),
        "cgst": rupees(item.cgst_paise),
        "sgst": rupees(item.sgst_paise),
        "line_total": rupees(item.line_total_paise),
    }


def _bill_to_dict(bill: Bill) -> dict:
    return {
        "bill_id": bill.id,
        "status": bill.status,
        "customer": bill.customer,
        "payment_mode": bill.payment_mode,
        "payment_reference": bill.payment_reference,
        "items": [_item_to_dict(i) for i in bill.items],
        "subtotal": rupees(bill.subtotal_paise),
        "cgst": rupees(bill.cgst_paise),
        "sgst": rupees(bill.sgst_paise),
        "total": rupees(bill.total_paise),
    }


def start_bill(
    ctx: RunContext[AgentDeps],
    customer: str | None = None,
    payment_mode: str | None = None,
) -> dict:
    """Start a draft bill. customer is only needed for a credit/khata sale
    or to tag a walk-in by name. payment_mode can be set now or at
    finalize_bill.
    """
    bill = billing_engine.start_bill(
        ctx.deps.session, customer=customer, payment_mode=payment_mode, telegram_chat_id=ctx.deps.chat_id
    )
    return _bill_to_dict(bill)


def get_bill(ctx: RunContext[AgentDeps], bill_id: int) -> dict:
    """View a bill's items/totals -- use before editing to find a
    bill_item_id."""
    bill = ctx.deps.session.get(Bill, bill_id)
    if bill is None:
        raise ModelRetry(f"Bill #{bill_id} does not exist.")
    return _bill_to_dict(bill)


def get_open_bill(ctx: RunContext[AgentDeps]) -> dict:
    """Most recent draft bill in this chat, if any -- use to recover the
    bill_id instead of relying on conversation memory.
    """
    from sqlalchemy import select

    bill = ctx.deps.session.execute(
        select(Bill)
        .where(Bill.telegram_chat_id == ctx.deps.chat_id, Bill.status == "draft")
        .order_by(Bill.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if bill is None:
        return {"found": False, "message": "No open draft bill in this chat."}
    return {"found": True, **_bill_to_dict(bill)}


def add_item(ctx: RunContext[AgentDeps], bill_id: int, product_query: str, qty: float) -> dict:
    """Add a line to a draft bill. qty is in the product's own unit (kg for
    loose, count for packeted). Refuses if qty exceeds current stock.
    """
    product = resolve_product(ctx.deps.session, product_query)
    item = billing_engine.add_item(ctx.deps.session, bill_id, product, qty)
    return _item_to_dict(item)


def remove_item(ctx: RunContext[AgentDeps], bill_id: int, bill_item_id: int) -> dict:
    """Remove a line from a draft bill. Use get_bill first if you don't
    know the bill_item_id."""
    bill = billing_engine.remove_item(ctx.deps.session, bill_id, bill_item_id)
    return _bill_to_dict(bill)


def change_quantity(
    ctx: RunContext[AgentDeps], bill_id: int, bill_item_id: int, new_qty: float
) -> dict:
    """Change the quantity of an existing line (e.g. "make it 6 Maggi")."""
    billing_engine.change_quantity(ctx.deps.session, bill_id, bill_item_id, new_qty)
    bill = ctx.deps.session.get(Bill, bill_id)
    return _bill_to_dict(bill)


def finalize_bill(
    ctx: RunContext[AgentDeps],
    bill_id: int,
    payment_mode: str | None = None,
    payment_reference: str | None = None,
    customer: str | None = None,
) -> dict:
    """Finalize a draft bill: decrements stock atomically (refuses the whole
    bill if any line lacks stock) and marks it finalized. payment_mode is
    cash/upi/card/credit -- required now or already set; credit posts the
    total to the customer's khata. customer can be passed here if the bill was
    started without one (e.g. a credit sale) -- do NOT cancel and restart the
    bill just to add a customer. Safe to call again on the same bill_id -- an
    already-finalized bill returns as-is, stock is never double-decremented.
    """
    bill = billing_engine.finalize_bill(
        ctx.deps.session,
        bill_id,
        payment_mode=payment_mode,
        payment_reference=payment_reference,
        customer=customer,
    )
    return _bill_to_dict(bill)


def quick_bill(
    ctx: RunContext[AgentDeps],
    items: list[QuickBillLine],
    payment_mode: str,
    customer: str | None = None,
    payment_reference: str | None = None,
) -> dict:
    """Create AND finalize a bill in one call for a complete order given at
    once, e.g. "make a bill: 2kg sugar, 4 Maggi, UPI". Prefer this over
    separate start_bill/add_item/finalize_bill when the owner hands over the
    whole order and payment together. items is a list of {product_query, qty};
    payment_mode is cash/upi/card/credit (credit needs a customer). All the
    granular tools' guardrails still apply. Use the granular flow instead only
    when the bill is edited across messages before finalizing.
    """
    if not items:
        raise ModelRetry("quick_bill needs at least one item; give it the order lines.")

    session = ctx.deps.session
    bill = billing_engine.start_bill(
        session, customer=customer, payment_mode=payment_mode, telegram_chat_id=ctx.deps.chat_id
    )
    for line in items:
        product = resolve_product(session, line.product_query)
        billing_engine.add_item(session, bill.id, product, line.qty)

    bill = billing_engine.finalize_bill(
        session, bill.id, payment_mode=payment_mode, payment_reference=payment_reference, customer=customer
    )
    return _bill_to_dict(bill)


def cancel_bill(ctx: RunContext[AgentDeps], bill_id: int) -> dict:
    """Cancel a draft bill. No stock effect -- stock is only touched by
    finalize_bill."""
    bill = billing_engine.cancel_bill(ctx.deps.session, bill_id)
    return _bill_to_dict(bill)
