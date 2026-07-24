"""Sales analysis deck generation (matplotlib charts embedded in python-pptx).

Numbers for the charts are recomputed directly from finalized bills here
(in paise, converted to float rupees only at plot time) rather than parsed
back out of the display-formatted strings tools/reports.py returns -- so a
"Rs 1,234.00"-style string never has to be re-parsed into a number.
"""
import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from pptx import Presentation
from pptx.util import Inches, Pt
from pydantic_ai import RunContext

from agent_deps import AgentDeps
from config import REPORT_DIR
from db.crud import finalized_bills_between, get_or_create_preferences
from tools.inventory import low_stock

CHART_COLORS = ["#0984e3", "#00b894", "#fdcb6e", "#e17055", "#6c5ce7", "#d63031"]


def _numeric_aggregates(bills):
    item_revenue_paise: dict[str, int] = defaultdict(int)
    payment_paise: dict[str, int] = defaultdict(int)
    slab_tax_paise: dict[float, int] = defaultdict(int)
    total_paise = 0
    tax_paise = 0
    for bill in bills:
        payment_paise[bill.payment_mode or "unknown"] += bill.total_paise
        total_paise += bill.total_paise
        tax_paise += bill.cgst_paise + bill.sgst_paise
        for item in bill.items:
            item_revenue_paise[item.product_name_snapshot] += item.line_total_paise
            slab_tax_paise[float(item.gst_percent_snapshot)] += item.cgst_paise + item.sgst_paise
    return item_revenue_paise, payment_paise, slab_tax_paise, total_paise, tax_paise


def _save_bar_chart(data: dict[str, float], title: str, ylabel: str, path):
    fig, ax = plt.subplots(figsize=(7, 4))
    labels = list(data.keys())
    values = list(data.values())
    ax.bar(labels, values, color=CHART_COLORS[: len(labels)] or CHART_COLORS[0])
    ax.set_title(title)
    ax.set_ylabel(ylabel)
    plt.xticks(rotation=25, ha="right")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def _save_pie_chart(data: dict[str, float], title: str, path):
    fig, ax = plt.subplots(figsize=(5, 4))
    labels = [k.upper() for k in data.keys()]
    values = list(data.values())
    ax.pie(values, labels=labels, autopct="%1.0f%%", colors=CHART_COLORS[: len(labels)])
    ax.set_title(title)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def _title_slide(prs, title, subtitle):
    slide = prs.slides.add_slide(prs.slide_layouts[0])
    slide.shapes.title.text = title
    slide.placeholders[1].text = subtitle
    return slide


def _chart_slide(prs, title, image_path):
    slide = prs.slides.add_slide(prs.slide_layouts[5])
    slide.shapes.title.text = title
    slide.shapes.add_picture(str(image_path), Inches(0.8), Inches(1.4), width=Inches(8.4))
    return slide


def _bullet_slide(prs, title, bullets: list[str]):
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = title
    body = slide.placeholders[1].text_frame
    body.clear()
    for i, line in enumerate(bullets):
        p = body.paragraphs[0] if i == 0 else body.add_paragraph()
        p.text = line
        p.font.size = Pt(18)
    return slide


def generate_sales_ppt(ctx: RunContext[AgentDeps], period_days: int = 7) -> dict:
    """Generate a PPTX sales deck for the last period_days days: revenue/tax
    overview, top products, payment split, GST by slab, stock health --
    with real charts.
    """
    session = ctx.deps.session
    prefs = get_or_create_preferences(session)
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=period_days)
    bills = finalized_bills_between(session, start, end)
    item_revenue, payment_paise, slab_tax, total_paise, tax_paise = _numeric_aggregates(bills)

    tmp_id = uuid.uuid4().hex[:8]
    top_items = dict(sorted(item_revenue.items(), key=lambda kv: kv[1], reverse=True)[:6])
    revenue_chart = REPORT_DIR / f"_tmp_top_{tmp_id}.png"
    payment_chart = REPORT_DIR / f"_tmp_pay_{tmp_id}.png"
    gst_chart = REPORT_DIR / f"_tmp_gst_{tmp_id}.png"

    _save_bar_chart(
        {k: v / 100 for k, v in top_items.items()} or {"No sales": 0},
        "Top Products by Revenue", "Revenue (Rs)", revenue_chart,
    )
    _save_pie_chart(
        {k: v / 100 for k, v in payment_paise.items()} or {"No sales": 1},
        "Sales by Payment Mode", payment_chart,
    )
    _save_bar_chart(
        {f"{slab:g}%": v / 100 for slab, v in sorted(slab_tax.items())} or {"No sales": 0},
        "GST Collected by Slab", "Tax (Rs)", gst_chart,
    )

    low_stock_data = low_stock(ctx)

    prs = Presentation()
    shop_name = prefs.shop_name or "Kirana Store"
    _title_slide(prs, f"{shop_name} - Sales Analysis", f"Last {period_days} days - generated {end.strftime('%d-%b-%Y')}")

    _bullet_slide(prs, "Overview", [
        f"Bills finalized: {len(bills)}",
        f"Total sales: Rs {total_paise / 100:,.2f}",
        f"Tax collected (CGST+SGST): Rs {tax_paise / 100:,.2f}",
        f"Average bill value: Rs {(total_paise / len(bills) / 100) if bills else 0:,.2f}",
    ])

    _chart_slide(prs, "Top Products by Revenue", revenue_chart)
    _chart_slide(prs, "Sales by Payment Mode", payment_chart)
    _chart_slide(prs, "GST Collected by Slab", gst_chart)

    if low_stock_data["count"]:
        _bullet_slide(prs, "Stock Health - Running Low", [
            f"{i['product']}: {i['stock']:g} {i['unit']} left (reorder at {i['reorder_level']:g})"
            for i in low_stock_data["items"][:8]
        ])
    else:
        _bullet_slide(prs, "Stock Health", ["All products above their reorder level."])

    path = REPORT_DIR / f"sales_analysis_{end.strftime('%Y%m%d')}_{tmp_id}.pptx"
    prs.save(str(path))

    for tmp in (revenue_chart, payment_chart, gst_chart):
        tmp.unlink(missing_ok=True)

    ctx.deps.pending_files.append(path)
    return {
        "filename": path.name,
        "period_days": period_days,
        "total_sales": f"{total_paise / 100:,.2f}",
        "bill_count": len(bills),
    }
