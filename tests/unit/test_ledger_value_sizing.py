"""Value-capped position sizing in PaperTradeLedger.open_trade."""
import src.notifier.ledger as ledgermod
from src.data.database import BrainCall
from src.notifier.ledger import PaperTradeLedger, _value_capped_quantity


def _call(db, call_id="c1", direction="BUY", stop_loss=95.0, target_price=115.0):
    bc = BrainCall(
        call_id=call_id, article_id=f"a-{call_id}", ticker="RELIANCE.NS",
        direction=direction, tier_depth=1, tier_conflict="Confirmed",
        conviction=0.9, hour_bucket=9, stop_loss=stop_loss,
        target_price=target_price, asset_class="equity",
    )
    db.add(bc); db.commit()
    return bc


def test_value_capped_quantity_qty_cap_binds():
    # ₹50 share: floor(10000/50)=200, capped by MAX_QTY=50
    assert _value_capped_quantity(50.0) == 50


def test_value_capped_quantity_value_cap_binds():
    # ₹502 share: floor(10000/502)=19 (< 50) -> 19
    assert _value_capped_quantity(502.0) == 19


def test_value_capped_quantity_boundary_exactly_50():
    # ₹200 share: floor(10000/200)=50 == MAX_QTY
    assert _value_capped_quantity(200.0) == 50


def test_value_capped_quantity_skips_over_budget():
    # one share already > ₹10k -> 0 (caller skips)
    assert _value_capped_quantity(12000.0) == 0
    assert _value_capped_quantity(0.0) == 0


def test_open_trade_sizes_by_value(in_memory_db, monkeypatch):
    db = in_memory_db
    monkeypatch.setattr(ledgermod.paper_broker, "mirror_open", lambda t: None)
    call = _call(db, stop_loss=480.0, target_price=520.0)
    t = PaperTradeLedger(db).open_trade(call, current_price=502.0)
    assert t.quantity == 19
    assert t.notional_inr == 19 * 502.0


def test_open_trade_skips_when_one_share_over_budget(in_memory_db, monkeypatch):
    db = in_memory_db
    monkeypatch.setattr(ledgermod.paper_broker, "mirror_open", lambda t: None)
    call = _call(db, stop_loss=11500.0, target_price=13000.0)
    t = PaperTradeLedger(db).open_trade(call, current_price=12000.0)
    assert t is None


def test_open_trade_over_budget_records_rejection(in_memory_db, monkeypatch):
    from src.notifier import trade_guard

    db = in_memory_db
    monkeypatch.setattr(ledgermod.paper_broker, "mirror_open", lambda t: None)
    trade_guard._REJECTIONS.clear()
    call = _call(db, stop_loss=11500.0, target_price=13000.0)
    t = PaperTradeLedger(db).open_trade(call, current_price=12000.0)
    assert t is None
    assert len(trade_guard._REJECTIONS) == 1
    assert "max trade value" in trade_guard._REJECTIONS[0]["reason"]
    trade_guard._REJECTIONS.clear()
