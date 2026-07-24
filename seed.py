"""Seed a starter catalogue of real Indian kirana SKUs at correct GST slabs.

Idempotent -- safe to run more than once; skips any product that already
exists by name. Creates the tables itself if they don't exist yet, so this
can run standalone before app.py ever has.
"""
from sqlalchemy import select

from db.database import Base, engine, session_scope
from db.models import Product

# (name, sku, hsn_code, unit, is_loose, cost_price, selling_price, gst_percent, stock, reorder_level)
CATALOGUE = [
    ("Loose Sugar", None, "1701", "kg", True, 38.00, 42.00, 0, 50, 10),
    ("Loose Basmati Rice", None, "1006", "kg", True, 55.00, 62.00, 0, 40, 10),
    ("Loose Toor Dal", None, "0713", "kg", True, 95.00, 108.00, 0, 30, 8),
    ("Loose Cardamom (Elaichi)", None, "0908", "g", True, 0.90, 1.20, 5, 2000, 300),
    ("Loose Mustard Oil", None, "1514", "ml", True, 0.11, 0.13, 5, 5000, 1000),
    ("Tata Salt 1kg", "TATA-SALT-1KG", "2501", "packet", False, 18.00, 22.00, 0, 60, 15),
    ("Aashirvaad Atta 5kg", "AASH-ATTA-5KG", "1101", "packet", False, 210.00, 235.00, 5, 25, 5),
    ("Fortune Sunflower Oil 1L", "FORT-SUNOIL-1L", "1512", "litre", False, 118.00, 135.00, 5, 30, 8),
    ("Amul Butter 100g", "AMUL-BUTTER-100G", "0405", "packet", False, 48.00, 58.00, 12, 40, 10),
    ("Amul Milk 500ml", "AMUL-MILK-500ML", "0401", "piece", False, 27.00, 30.00, 0, 40, 10),
    ("Maggi 70g", "MAGGI-70G", "1902", "packet", False, 10.00, 14.00, 12, 100, 20),
    ("Parle-G", "PARLEG-PKT", "1905", "packet", False, 8.00, 10.00, 18, 150, 30),
    ("Surf Excel 1kg", "SURF-EXCEL-1KG", "3402", "packet", False, 95.00, 115.00, 18, 25, 5),
    ("Farm Eggs (dozen)", "EGGS-DOZEN", "0407", "dozen", False, 65.00, 78.00, 0, 20, 5),
]


def run() -> None:
    Base.metadata.create_all(engine)
    with session_scope() as session:
        created, skipped = 0, 0
        for name, sku, hsn, unit, is_loose, cost, sell, gst, stock, reorder in CATALOGUE:
            existing = session.execute(select(Product).where(Product.name == name)).scalar_one_or_none()
            if existing:
                skipped += 1
                continue
            session.add(
                Product(
                    name=name,
                    sku=sku,
                    hsn_code=hsn,
                    unit=unit,
                    is_loose=is_loose,
                    cost_price_paise=round(cost * 100),
                    selling_price_paise=round(sell * 100),
                    gst_percent=gst,
                    stock_qty=stock,
                    reorder_level=reorder,
                )
            )
            created += 1
        print(f"Seeded {created} product(s), skipped {skipped} already present.")


if __name__ == "__main__":
    run()
