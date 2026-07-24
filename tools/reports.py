"""Reporting tools -- read-only aggregates over finalized bills.

Everything here filters status == 'finalized': drafts and cancelled bills
never contributed stock movement or revenue, so they're excluded from every
report by construction, not by convention.
"""
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

from pydantic_ai import RunContext

from agent_deps import AgentDeps
from db.crud import finalized_bills_between
from db.models import Bill
from services.gst import rupees


def _day_range(day: date) -> tuple[datetime, datetime]:
    start = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    return start, start + timedelta(days=1)


def _summarize(bills: list[Bill]) -> dict:
    by_payment: dict[str, int] = defaultdict(int)
    item_qty: dict[str, float] = defaultdict(float)
    item_revenue: dict[str, int] = defaultdict(int)
    subtotal = cgst = sgst = total = 0

    for bill in bills:
        by_payment[bill.payment_mode or "unknown"] += bill.total_paise
        subtotal += bill.subtotal_paise
        cgst += bill.cgst_paise
        sgst += bill.sgst_paise
        total += bill.total_paise
        for item in bill.items:
            item_qty[item.product_name_snapshot] += float(item.qty)
            item_revenue[item.product_name_snapshot] += item.line_total_paise

    top_items = sorted(item_revenue.items(), key=lambda kv: kv[1], reverse=True)[:5]

    return {
        "bill_count": len(bills),
        "subtotal": rupees(subtotal),
        "cgst": rupees(cgst),
        "sgst": rupees(sgst),
        "tax_collected": rupees(cgst + sgst),
        "total": rupees(total),
        "by_payment_mode": {k: rupees(v) for k, v in by_payment.items()},
        "top_items": [
            {"product": name, "qty_sold": item_qty[name], "revenue": rupees(rev)}
            for name, rev in top_items
        ],
    }


def daily_summary(ctx: RunContext[AgentDeps], day: str | None = None) -> dict:
    """Sales summary for today (or a given YYYY-MM-DD date): totals, tax,
    payment split, top items."""
    target_day = date.fromisoformat(day) if day else datetime.now(timezone.utc).date()
    start, end = _day_range(target_day)
    bills = finalized_bills_between(ctx.deps.session, start, end)
    return {"period": str(target_day), **_summarize(bills)}


def weekly_summary(ctx: RunContext[AgentDeps], week_start: str | None = None) -> dict:
    """Sales summary for 7 days from week_start (YYYY-MM-DD), default this
    week (Monday through today)."""
    if week_start:
        start_day = date.fromisoformat(week_start)
    else:
        today = datetime.now(timezone.utc).date()
        start_day = today - timedelta(days=today.weekday())
    start, _ = _day_range(start_day)
    end = start + timedelta(days=7)
    bills = finalized_bills_between(ctx.deps.session, start, end)
    return {"period": f"{start_day} to {(start_day + timedelta(days=6))}", **_summarize(bills)}


def top_products(ctx: RunContext[AgentDeps], period_days: int = 7, limit: int = 5) -> dict:
    """Best-selling products by revenue over the last period_days days."""
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=period_days)
    bills = finalized_bills_between(ctx.deps.session, start, end)
    summary = _summarize(bills)
    return {"period_days": period_days, "top_items": summary["top_items"][:limit]}


def sales_by_payment(ctx: RunContext[AgentDeps], period_days: int = 1) -> dict:
    """Cash vs UPI vs card vs credit split over the last period_days days."""
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=period_days)
    bills = finalized_bills_between(ctx.deps.session, start, end)
    return {"period_days": period_days, "by_payment_mode": _summarize(bills)["by_payment_mode"]}


def gst_report(ctx: RunContext[AgentDeps], period_days: int = 30) -> dict:
    """GST collected over the last period_days days, by slab (CGST/SGST),
    for filing."""
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=period_days)
    bills = finalized_bills_between(ctx.deps.session, start, end)

    by_slab: dict[float, dict[str, int]] = defaultdict(lambda: {"taxable": 0, "cgst": 0, "sgst": 0})
    for bill in bills:
        for item in bill.items:
            slab = float(item.gst_percent_snapshot)
            by_slab[slab]["taxable"] += item.line_subtotal_paise
            by_slab[slab]["cgst"] += item.cgst_paise
            by_slab[slab]["sgst"] += item.sgst_paise

    return {
        "period_days": period_days,
        "by_slab": {
            f"{slab}%": {
                "taxable": rupees(v["taxable"]),
                "cgst": rupees(v["cgst"]),
                "sgst": rupees(v["sgst"]),
                "total_tax": rupees(v["cgst"] + v["sgst"]),
            }
            for slab, v in sorted(by_slab.items())
        },
    }
