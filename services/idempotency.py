"""Transport-level idempotency: Telegram redelivers updates it didn't get a
timely ack for, which would otherwise replay a whole message (and every tool
call inside it) a second time. This is the first line of defense; the
status-guarded finalize_bill in billing_engine is the second, for cases (e.g.
the owner just typing "finalize" twice) this layer doesn't cover.
"""
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from db.models import ProcessedUpdate


def claim_update(session: Session, update_id: int) -> bool:
    """Returns True if this update_id hasn't been processed yet (and marks it
    processed, in the same transaction as the work that follows). Returns
    False if it's a duplicate delivery -- caller should skip processing."""
    session.add(ProcessedUpdate(update_id=update_id))
    try:
        session.flush()
        return True
    except IntegrityError:
        session.rollback()
        return False
