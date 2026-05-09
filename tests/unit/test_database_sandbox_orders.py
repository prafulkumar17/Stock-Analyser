"""Tests for the SandboxOrder model."""
from uuid import uuid4

from src.data.database import SandboxOrder


def test_sandbox_order_can_be_inserted_and_queried(in_memory_db):
    trade_id = uuid4().hex
    row = SandboxOrder(
        trade_id=trade_id,
        action="open",
        instrument_key="NSE_EQ|INE002A01018",
        quantity=10,
        transaction_type="BUY",
        status="sent",
        upstox_order_id="abc-123",
    )
    in_memory_db.add(row)
    in_memory_db.commit()

    fetched = in_memory_db.query(SandboxOrder).first()
    assert fetched.trade_id == trade_id
    assert fetched.action == "open"
    assert fetched.instrument_key == "NSE_EQ|INE002A01018"
    assert fetched.quantity == 10
    assert fetched.transaction_type == "BUY"
    assert fetched.status == "sent"
    assert fetched.upstox_order_id == "abc-123"
    assert fetched.error_msg is None
    assert fetched.created_at is not None


def test_sandbox_order_error_row_has_no_upstox_order_id(in_memory_db):
    trade_id = uuid4().hex
    row = SandboxOrder(
        trade_id=trade_id,
        action="close",
        instrument_key="NSE_EQ|INE002A01018",
        quantity=10,
        transaction_type="SELL",
        status="error",
        error_msg="HTTP 401 from Upstox",
    )
    in_memory_db.add(row)
    in_memory_db.commit()

    fetched = in_memory_db.query(SandboxOrder).filter_by(status="error").first()
    assert fetched.upstox_order_id is None
    assert fetched.error_msg == "HTTP 401 from Upstox"
