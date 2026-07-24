"""GST invoice PDF generation (ReportLab)."""
from pydantic_ai import ModelRetry, RunContext
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from agent_deps import AgentDeps
from config import INVOICE_DIR
from db.crud import get_or_create_preferences
from db.models import Bill
from services.gst import rupees


def generate_invoice_pdf(ctx: RunContext[AgentDeps], bill_id: int) -> dict:
    """Generate a GST invoice PDF for a finalized bill (per-item HSN/CGST/SGST
    breakup). Only works once finalized -- a draft can still change.
    """
    session = ctx.deps.session
    bill = session.get(Bill, bill_id)
    if bill is None:
        raise ModelRetry(f"Bill #{bill_id} does not exist.")
    if bill.status != "finalized":
        raise ModelRetry(f"Bill #{bill_id} is {bill.status}, not finalized -- finalize it first.")

    prefs = get_or_create_preferences(session)
    path = INVOICE_DIR / f"invoice_{bill.id}.pdf"

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("ShopTitle", parent=styles["Title"], fontSize=16, spaceAfter=2)
    small = ParagraphStyle("Small", parent=styles["Normal"], fontSize=9, textColor=colors.grey)

    doc = SimpleDocTemplate(
        str(path), pagesize=A4,
        leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
    )
    story = []

    shop_name = prefs.shop_name or "Kirana Store"
    story.append(Paragraph(shop_name, title_style))
    meta_bits = []
    if prefs.address:
        meta_bits.append(prefs.address)
    if prefs.gstin:
        meta_bits.append(f"GSTIN: {prefs.gstin}")
    if meta_bits:
        story.append(Paragraph(" | ".join(meta_bits), small))
    story.append(Spacer(1, 8))

    story.append(Paragraph("TAX INVOICE", ParagraphStyle("H2", parent=styles["Heading2"])))
    info_table = Table(
        [
            ["Invoice #", str(bill.id), "Date", bill.finalized_at.strftime("%d-%b-%Y %H:%M")],
            ["Customer", bill.customer or "Walk-in", "Payment", (bill.payment_mode or "-").upper()],
        ],
        colWidths=[70, 150, 70, 150],
    )
    info_table.setStyle(TableStyle([
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
        ("FONTNAME", (2, 0), (2, -1), "Helvetica-Bold"),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(info_table)
    story.append(Spacer(1, 10))

    header = ["Item", "HSN", "Qty", "Unit", "Rate (Rs)", "Taxable (Rs)", "CGST (Rs)", "SGST (Rs)", "Total (Rs)"]
    rows = [header]
    for item in bill.items:
        rows.append([
            item.product_name_snapshot,
            item.hsn_code_snapshot,
            f"{float(item.qty):g}",
            item.unit_snapshot,
            rupees(item.unit_price_paise),
            rupees(item.line_subtotal_paise),
            rupees(item.cgst_paise),
            rupees(item.sgst_paise),
            rupees(item.line_total_paise),
        ])

    item_table = Table(rows, colWidths=[95, 45, 35, 40, 55, 60, 55, 55, 60], repeatRows=1)
    item_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2d3436")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("ALIGN", (2, 0), (-1, -1), "RIGHT"),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#b2bec3")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f5f6fa")]),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(item_table)
    story.append(Spacer(1, 10))

    totals_rows = [
        ["Subtotal", rupees(bill.subtotal_paise)],
        ["CGST", rupees(bill.cgst_paise)],
        ["SGST", rupees(bill.sgst_paise)],
        ["Grand Total", rupees(bill.total_paise)],
    ]
    totals_table = Table(totals_rows, colWidths=[400, 100])
    totals_table.setStyle(TableStyle([
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("ALIGN", (1, 0), (1, -1), "RIGHT"),
        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
        ("LINEABOVE", (0, -1), (-1, -1), 0.8, colors.black),
        ("TOPPADDING", (0, -1), (-1, -1), 6),
    ]))
    story.append(totals_table)

    doc.build(story)

    ctx.deps.pending_files.append(path)
    return {"bill_id": bill.id, "filename": path.name, "total": rupees(bill.total_paise)}
