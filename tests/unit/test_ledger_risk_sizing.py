"""Risk-based position sizing in PaperTradeLedger.open_trade."""
import src.notifier.ledger as ledgermod
from src.data.database import BrainCall
from src.notifier.ledger import PaperTradeLedger


def _call(db, call_id="c1", direction="BUY", stop_loss=95.0, target_price=115.0):
    bc = BrainCall(
        call_id=call_id, article_id=f"a-{call_id}", ticker="RELIANCE.NS",
        direction=direction, tier_depth=1, tier_conflict="Confirmed",
        conviction=0.9, hour_bucket=9, stop_loss=stop_loss,
        target_price=target_price, asset_class="equity",
    )
    db.add(bc); db.commit()
    return bc


def test_sizes_by_equal_risk(in_memory_db, monkeypatch):
    db = in_memory_db
    monkeypatch.setattr(ledgermod, "RISK_PER_TRADE_INR", 1000.0)
    monkeypatch.setattr(ledgermod, "MAX_NOTIONAL_INR", 1_000_000.0)
    monkeypatch.setattr(ledgermod.paper_broker, "mirror_open", lambda t: None)

    # entry 100, stop 95 -> risk Rs 5/share -> qty = 1000/5 = 200
    call = _call(db, stop_loss=95.0)
    t = PaperTradeLedger(db).open_trade(call, current_price=100.0)
    assert t.quantity == 200.0
    assert t.notional_inr == 20000.0  # 200 * 100


def test_wide_stop_gets_smaller_position_same_risk(in_memory_db, monkeypatch):
    db = in_memory_db
    monkeypatch.setattr(ledgermod, "RISK_PER_TRADE_INR", 1000.0)
    monkeypatch.setattr(ledgermod, "MAX_NOTIONAL_INR", 1_000_000.0)
    monkeypatch.setattr(ledgermod.paper_broker, "mirror_open", lambda t: None)

    # entry 100, stop 90 -> risk Rs 10/share -> qty = 100 (half of the 5-wide case)
    call = _call(db, stop_loss=90.0)
    t = PaperTradeLedger(db).open_trade(call, current_price=100.0)
    assert t.quantity == 100.0
    # risk at stop is identical to the tight-stop trade: 10 * 100 = Rs 1000
    assert abs((100.0 - t.stop_loss) * t.quantity - 1000.0) < 1e-6


def test_max_notional_caps_tight_stop(in_memory_db, monkeypatch):
    db = in_memory_db
    monkeypatch.setattr(ledgermod, "RISK_PER_TRADE_INR", 1000.0)
    monkeypatch.setattr(ledgermod, "MAX_NOTIONAL_INR", 50000.0)
    monkeypatch.setattr(ledgermod.paper_broker, "mirror_open", lambda t: None)

    # stop 99.5 -> risk 0.5/share -> qty 2000 -> notional 200k, capped to 50k
    call = _call(db, stop_loss=99.5)
    t = PaperTradeLedger(db).open_trade(call, current_price=100.0)
    assert t.notional_inr == 50000.0
    assert t.quantity == 500.0  # 50000 / 100
