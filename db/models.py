"""SQLAlchemy models for the store.

Money is stored as integer paise (never float) so GST rounding is exact.
Quantities use Numeric so loose items (2.5 kg sugar) are represented precisely.
"""
from datetime import datetime, timezone

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from db.database import Base

UNITS = ("kg", "g", "litre", "ml", "packet", "dozen", "piece")
PAYMENT_MODES = ("cash", "upi", "card", "credit")
BILL_STATUSES = ("draft", "finalized", "cancelled")
KHATA_TXN_TYPES = ("credit", "payment")


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (CheckConstraint("stock_qty >= 0", name="ck_product_stock_nonneg"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    sku: Mapped[str | None] = mapped_column(String(60), unique=True, nullable=True)
    hsn_code: Mapped[str] = mapped_column(String(20), nullable=False)
    unit: Mapped[str] = mapped_column(String(10), nullable=False)
    is_loose: Mapped[bool] = mapped_column(default=False)
    cost_price_paise: Mapped[int] = mapped_column(nullable=False)
    selling_price_paise: Mapped[int] = mapped_column(nullable=False)
    gst_percent: Mapped[float] = mapped_column(Numeric(4, 2), nullable=False, default=0)
    stock_qty: Mapped[float] = mapped_column(Numeric(12, 3), nullable=False, default=0)
    reorder_level: Mapped[float] = mapped_column(Numeric(12, 3), nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(default=_now)
    updated_at: Mapped[datetime] = mapped_column(default=_now, onupdate=_now)


class Bill(Base):
    __tablename__ = "bills"
    __table_args__ = (
        CheckConstraint(f"status IN {BILL_STATUSES}", name="ck_bill_status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="draft")
    customer: Mapped[str | None] = mapped_column(String(120), nullable=True)
    payment_mode: Mapped[str | None] = mapped_column(String(10), nullable=True)
    payment_reference: Mapped[str | None] = mapped_column(String(120), nullable=True)
    subtotal_paise: Mapped[int] = mapped_column(default=0)
    cgst_paise: Mapped[int] = mapped_column(default=0)
    sgst_paise: Mapped[int] = mapped_column(default=0)
    total_paise: Mapped[int] = mapped_column(default=0)
    telegram_chat_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(120), unique=True, nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=_now)
    finalized_at: Mapped[datetime | None] = mapped_column(nullable=True)

    items: Mapped[list["BillItem"]] = relationship(back_populates="bill", cascade="all, delete-orphan")


class BillItem(Base):
    __tablename__ = "bill_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    bill_id: Mapped[int] = mapped_column(ForeignKey("bills.id"), nullable=False)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), nullable=False)
    # Snapshots at time of sale -- an invoice must never change because the
    # product's price/HSN changed later.
    product_name_snapshot: Mapped[str] = mapped_column(String(120), nullable=False)
    hsn_code_snapshot: Mapped[str] = mapped_column(String(20), nullable=False)
    unit_snapshot: Mapped[str] = mapped_column(String(10), nullable=False)
    unit_price_paise: Mapped[int] = mapped_column(nullable=False)
    gst_percent_snapshot: Mapped[float] = mapped_column(Numeric(4, 2), nullable=False)
    qty: Mapped[float] = mapped_column(Numeric(12, 3), nullable=False)
    line_subtotal_paise: Mapped[int] = mapped_column(nullable=False)
    cgst_paise: Mapped[int] = mapped_column(default=0)
    sgst_paise: Mapped[int] = mapped_column(default=0)
    line_total_paise: Mapped[int] = mapped_column(nullable=False)

    bill: Mapped["Bill"] = relationship(back_populates="items")
    product: Mapped["Product"] = relationship()


class Khata(Base):
    __tablename__ = "khatas"

    id: Mapped[int] = mapped_column(primary_key=True)
    customer: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    balance_paise: Mapped[int] = mapped_column(default=0)  # positive = customer owes the shop
    created_at: Mapped[datetime] = mapped_column(default=_now)
    updated_at: Mapped[datetime] = mapped_column(default=_now, onupdate=_now)

    transactions: Mapped[list["KhataTransaction"]] = relationship(back_populates="khata")


class KhataTransaction(Base):
    __tablename__ = "khata_transactions"
    __table_args__ = (
        CheckConstraint(f"type IN {KHATA_TXN_TYPES}", name="ck_khata_txn_type"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    khata_id: Mapped[int] = mapped_column(ForeignKey("khatas.id"), nullable=False)
    type: Mapped[str] = mapped_column(String(10), nullable=False)
    amount_paise: Mapped[int] = mapped_column(nullable=False)
    bill_id: Mapped[int | None] = mapped_column(ForeignKey("bills.id"), nullable=True)
    note: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=_now)

    khata: Mapped["Khata"] = relationship(back_populates="transactions")


class Preference(Base):
    """Singleton row (id=1). Durable owner preferences -- read fresh into the
    system prompt on every turn, so they survive a /new chat and a restart."""

    __tablename__ = "preferences"

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    shop_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    gstin: Mapped[str | None] = mapped_column(String(20), nullable=True)
    address: Mapped[str | None] = mapped_column(String(300), nullable=True)
    default_payment: Mapped[str | None] = mapped_column(String(10), nullable=True)
    preferred_atta_product_id: Mapped[int | None] = mapped_column(
        ForeignKey("products.id"), nullable=True
    )
    # Free-form JSON-encoded dict for any preference key that isn't one of the
    # fixed columns above, so `set_preference` never has to reject a key.
    custom_json: Mapped[str | None] = mapped_column(String, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(default=_now, onupdate=_now)


class ProcessedUpdate(Base):
    """Records Telegram update_ids we've already acted on. Telegram redelivers
    updates on timeout; this makes reprocessing a no-op at the transport layer,
    independent of any single tool's own idempotency."""

    __tablename__ = "processed_updates"

    update_id: Mapped[int] = mapped_column(primary_key=True)
    processed_at: Mapped[datetime] = mapped_column(default=_now)
