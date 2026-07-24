"""Bill lifecycle: draft -> add/remove/change items -> finalize (or cancel).

Stock is only ever touched in finalize_bill. Everything before that is just
rows in bill_items -- so an abandoned or edited draft never has to be
"un-decremented".
"""
from datetime import datetime, timezone
from decimal import Decimal

from pydantic_ai import ModelRetry
from sqlalchemy import update
from sqlalchemy.orm import Session

from db.models import Bill, BillItem, Product
from services import khata_engine
from services.gst import line_amount_paise, split_gst_paise
from services.stock_engine import InsufficientStockError, decrement_stock


class BillNotFoundError(ModelRetry):
    pass


class BillNotDraftError(ModelRetry):
    pass


def _get_draft_bill(session: Session, bill_id: int) -> Bill:
    bill = session.get(Bill, bill_id)
    if bill is None:
        raise BillNotFoundError(f"Bill #{bill_id} does not exist.")
    if bill.status != "draft":
        raise BillNotDraftError(f"Bill #{bill_id} is {bill.status}, not draft.")
    return bill


def start_bill(
    session: Session,
    customer: str | None = None,
    payment_mode: str | None = None,
    telegram_chat_id: str | None = None,
) -> Bill:
    bill = Bill(
        status="draft",
        customer=customer,
        payment_mode=payment_mode,
        telegram_chat_id=telegram_chat_id,
    )
    session.add(bill)
    session.flush()
    return bill


def add_item(session: Session, bill_id: int, product: Product, qty) -> BillItem:
    """Soft oversell check here (fast feedback while building the bill);
    the hard, atomic check happens again in finalize_bill against whatever
    stock actually remains at that moment.

    qty arrives as a plain float/int from the tool layer (the model's JSON
    args) -- converted via str() to Decimal here, since Decimal(2.5) keeps
    float's binary-representation noise while Decimal(str(2.5)) doesn't.
    """
    qty = Decimal(str(qty))
    bill = _get_draft_bill(session, bill_id)
    if qty <= 0:
        raise ModelRetry("Quantity must be positive.")

    already_in_bill = sum(
        (Decimal(item.qty) for item in bill.items if item.product_id == product.id),
        Decimal("0"),
    )
    if already_in_bill + qty > Decimal(product.stock_qty):
        raise InsufficientStockError(product.name, Decimal(product.stock_qty), already_in_bill + qty)

    subtotal = line_amount_paise(product.selling_price_paise, qty)
    gst_total, cgst, sgst = split_gst_paise(subtotal, Decimal(product.gst_percent))

    item = BillItem(
        bill_id=bill.id,
        product_id=product.id,
        product_name_snapshot=product.name,
        hsn_code_snapshot=product.hsn_code,
        unit_snapshot=product.unit,
        unit_price_paise=product.selling_price_paise,
        gst_percent_snapshot=product.gst_percent,
        qty=qty,
        line_subtotal_paise=subtotal,
        cgst_paise=cgst,
        sgst_paise=sgst,
        line_total_paise=subtotal + gst_total,
    )
    session.add(item)
    session.flush()
    _recompute_totals(session, bill)
    return item


def remove_item(session: Session, bill_id: int, bill_item_id: int) -> Bill:
    bill = _get_draft_bill(session, bill_id)
    item = session.get(BillItem, bill_item_id)
    if item is None or item.bill_id != bill.id:
        raise ModelRetry(f"Bill item #{bill_item_id} is not on bill #{bill_id}.")
    session.delete(item)
    session.flush()
    _recompute_totals(session, bill)
    return bill


def change_quantity(session: Session, bill_id: int, bill_item_id: int, new_qty) -> BillItem:
    new_qty = Decimal(str(new_qty))
    bill = _get_draft_bill(session, bill_id)
    item = session.get(BillItem, bill_item_id)
    if item is None or item.bill_id != bill.id:
        raise ModelRetry(f"Bill item #{bill_item_id} is not on bill #{bill_id}.")
    if new_qty <= 0:
        raise ModelRetry("Quantity must be positive; use remove_item to drop a line.")

    product = item.product
    other_items_qty = sum(
        (Decimal(i.qty) for i in bill.items if i.product_id == product.id and i.id != item.id),
        Decimal("0"),
    )
    if other_items_qty + new_qty > Decimal(product.stock_qty):
        raise InsufficientStockError(product.name, Decimal(product.stock_qty), other_items_qty + new_qty)

    subtotal = line_amount_paise(item.unit_price_paise, new_qty)
    gst_total, cgst, sgst = split_gst_paise(subtotal, Decimal(item.gst_percent_snapshot))
    item.qty = new_qty
    item.line_subtotal_paise = subtotal
    item.cgst_paise = cgst
    item.sgst_paise = sgst
    item.line_total_paise = subtotal + gst_total
    session.flush()
    _recompute_totals(session, bill)
    return item


def _recompute_totals(session: Session, bill: Bill) -> None:
    session.refresh(bill, attribute_names=["items"])
    bill.subtotal_paise = sum(i.line_subtotal_paise for i in bill.items)
    bill.cgst_paise = sum(i.cgst_paise for i in bill.items)
    bill.sgst_paise = sum(i.sgst_paise for i in bill.items)
    bill.total_paise = bill.subtotal_paise + bill.cgst_paise + bill.sgst_paise
    session.flush()


def cancel_bill(session: Session, bill_id: int) -> Bill:
    bill = _get_draft_bill(session, bill_id)
    bill.status = "cancelled"
    session.flush()
    return bill


def finalize_bill(
    session: Session,
    bill_id: int,
    payment_mode: str | None = None,
    payment_reference: str | None = None,
    customer: str | None = None,
) -> Bill:
    """Idempotent: a re-finalized bill is returned unchanged, never
    double-decremented. The status flip is the atomic guard -- the UPDATE only
    succeeds from status='draft', so concurrent finalizes can't both pass.
    customer, like payment_mode, may be supplied here rather than at start_bill.
    """
    bill = session.get(Bill, bill_id)
    if bill is None:
        raise BillNotFoundError(f"Bill #{bill_id} does not exist.")
    if bill.status == "finalized":
        return bill
    if bill.status == "cancelled":
        raise BillNotDraftError(f"Bill #{bill_id} was cancelled and can't be finalized.")
    if not bill.items:
        raise ModelRetry(f"Bill #{bill_id} has no items.")

    if customer is not None:
        bill.customer = customer

    effective_payment_mode = payment_mode or bill.payment_mode
    if not effective_payment_mode:
        raise ModelRetry("A payment mode (cash/upi/card/credit) is required to finalize.")
    if effective_payment_mode == "credit" and not (bill.customer):
        raise ModelRetry("A customer name is required to bill on credit.")

    # SAVEPOINT: an oversell partway through must undo the status flip and any
    # earlier decrements. pydantic-ai swallows a raised ModelRetry (so
    # session_scope's rollback never sees it), but the savepoint rolls back
    # synchronously on __exit__ before that happens -- so the undo is guaranteed.
    with session.begin_nested():
        result = session.execute(
            update(Bill)
            .where(Bill.id == bill_id, Bill.status == "draft")
            .values(status="finalized")
        )
        if result.rowcount != 1:
            # Lost the race to another finalize call; re-read and return its result.
            session.refresh(bill)
            return bill

        bill.payment_mode = effective_payment_mode
        if payment_reference:
            bill.payment_reference = payment_reference

        for item in bill.items:
            decrement_stock(session, item.product_id, Decimal(item.qty))

        bill.finalized_at = datetime.now(timezone.utc)
        session.flush()

        if bill.payment_mode == "credit":
            khata_engine.credit_customer(
                session,
                bill.customer,
                bill.total_paise,
                bill_id=bill.id,
                note=f"Bill #{bill.id} on credit",
            )

    return bill

