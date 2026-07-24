"""GST math. All money in, money out is integer paise -- never float --
so a bill's printed breakup always foots exactly to the total.
"""
from decimal import ROUND_HALF_UP, Decimal


def line_amount_paise(unit_price_paise: int, qty: Decimal) -> int:
    """Round(price * qty) to the nearest paise, half up."""
    total = Decimal(unit_price_paise) * Decimal(qty)
    return int(total.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def split_gst_paise(taxable_paise: int, gst_percent: Decimal) -> tuple[int, int, int]:
    """Intra-state split: GST = taxable * gst%, divided evenly into CGST/SGST.

    Returns (gst_total_paise, cgst_paise, sgst_paise). Any odd paise from an
    indivisible split goes to SGST (cgst is the floor half) so cgst_paise +
    sgst_paise always equals gst_total_paise exactly -- no rounding drift in
    the printed breakup.
    """
    gst_total = (Decimal(taxable_paise) * Decimal(gst_percent) / Decimal(100)).quantize(
        Decimal("1"), rounding=ROUND_HALF_UP
    )
    gst_total = int(gst_total)
    cgst = gst_total // 2
    sgst = gst_total - cgst
    return gst_total, cgst, sgst


def rupees(paise: int) -> str:
    """Format paise as a rupee string for display, e.g. 32400 -> '324.00'."""
    sign = "-" if paise < 0 else ""
    paise = abs(paise)
    return f"{sign}{paise // 100}.{paise % 100:02d}"


def paise_from_rupees(amount) -> int:
    """Parse a rupee amount (str/float/Decimal) the model passes in as a tool
    argument into exact integer paise."""
    return int((Decimal(str(amount)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
