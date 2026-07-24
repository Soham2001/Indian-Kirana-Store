"""Khata (credit ledger) business logic -- one engine shared by finalize_bill
(credit-mode sales) and tools/khata.py (direct "put X on credit"), so the
balance-mutation rules can't drift into two copies.
"""
from pydantic_ai import ModelRetry
from sqlalchemy.orm import Session

from db.crud import get_khata, get_or_create_khata
from db.models import Khata, KhataTransaction


class KhataNotFoundError(ModelRetry):
    pass


def credit_customer(
    session: Session,
    customer: str,
    amount_paise: int,
    bill_id: int | None = None,
    note: str | None = None,
) -> Khata:
    """First-time customers get a khata created on the spot -- extending
    credit to a new customer is a normal kirana action, unlike settling one."""
    if amount_paise <= 0:
        raise ModelRetry("Credit amount must be positive.")
    khata = get_or_create_khata(session, customer)
    khata.balance_paise += amount_paise
    session.add(
        KhataTransaction(
            khata_id=khata.id,
            type="credit",
            amount_paise=amount_paise,
            bill_id=bill_id,
            note=note,
        )
    )
    session.flush()
    return khata


def record_payment(session: Session, customer: str, amount_paise: int) -> Khata:
    """Refuses to settle a khata that was never opened -- per the assignment's
    guardrail list, this is a refuse, not a silent auto-create."""
    if amount_paise <= 0:
        raise ModelRetry("Payment amount must be positive.")
    khata = get_khata(session, customer)
    if khata is None:
        raise KhataNotFoundError(f"No khata exists for '{customer}'.")
    khata.balance_paise -= amount_paise
    session.add(
        KhataTransaction(
            khata_id=khata.id,
            type="payment",
            amount_paise=amount_paise,
        )
    )
    session.flush()
    return khata


def customer_balance(session: Session, customer: str) -> Khata | None:
    return get_khata(session, customer)


def customer_history(session: Session, customer: str, limit: int = 20) -> list[KhataTransaction]:
    khata = get_khata(session, customer)
    if khata is None:
        return []
    txns = sorted(khata.transactions, key=lambda t: t.created_at, reverse=True)
    return txns[:limit]
