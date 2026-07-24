"""Khata (customer credit ledger) tools."""
from pydantic_ai import RunContext

from agent_deps import AgentDeps
from services import khata_engine
from services.gst import paise_from_rupees, rupees


def credit_customer(ctx: RunContext[AgentDeps], customer: str, amount: float, note: str | None = None) -> dict:
    """Add an amount (rupees) to a customer's khata directly -- not tied to a
    bill (finalize_bill with payment_mode="credit" does that automatically).
    Creates the khata if new.
    """
    khata = khata_engine.credit_customer(
        ctx.deps.session, customer, paise_from_rupees(amount), note=note
    )
    return {"customer": khata.customer, "balance": rupees(khata.balance_paise)}


def record_payment(ctx: RunContext[AgentDeps], customer: str, amount: float) -> dict:
    """Record a customer paying down their khata (rupees). Refuses if no
    khata exists for that customer.
    """
    khata = khata_engine.record_payment(ctx.deps.session, customer, paise_from_rupees(amount))
    return {"customer": khata.customer, "balance": rupees(khata.balance_paise)}


def customer_balance(ctx: RunContext[AgentDeps], customer: str) -> dict:
    """What a customer currently owes on their khata."""
    khata = khata_engine.customer_balance(ctx.deps.session, customer)
    if khata is None:
        return {"found": False, "message": f"No khata exists for '{customer}'."}
    return {"found": True, "customer": khata.customer, "balance": rupees(khata.balance_paise)}


def customer_history(ctx: RunContext[AgentDeps], customer: str, limit: int = 20) -> dict:
    """Recent khata transactions (credits and payments) for a customer."""
    txns = khata_engine.customer_history(ctx.deps.session, customer, limit=limit)
    return {
        "customer": customer,
        "transactions": [
            {
                "type": t.type,
                "amount": rupees(t.amount_paise),
                "bill_id": t.bill_id,
                "note": t.note,
                "at": t.created_at.isoformat(),
            }
            for t in txns
        ],
    }
