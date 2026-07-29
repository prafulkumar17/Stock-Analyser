from datetime import date
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest

import src.options.approval as approval
from src.data.database import BrainCall, PaperTrade
from src.options.chain_fetcher import OptionSnapshot
from src.options.levels import compute_option_levels
from src.options.proposals import create_proposal


@pytest.fixture(autouse=True)
def _enable_option_trades(monkeypatch):
    # The option approval tests need option opening enabled.
    monkeypatch.setenv("ENABLE_OPTION_TRADES", "1")

IST = ZoneInfo("Asia/Kolkata")


def _make_equity_call(db, call_id="c1", ticker="RELIANCE.NS", direction="BUY",
                       stop_loss=240.0, target_price=270.0):
    c = BrainCall(
        call_id=call_id, article_id=f"a-{call_id}",
        ticker=ticker, direction=direction,
        entry_price="x", entry_window="now",
        stop_loss=stop_loss, target_price=target_price,
        time_horizon_days=5, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector="IT", generated_by="news_event", hour_bucket=12345,
        asset_class="equity",
    )
    db.add(c); db.commit()
    return c


def _make_pending_proposal(db, call, asset_class="equity", entry=100.0):
    return create_proposal(db, call, proposed_entry_price=entry, segment="NSE")


def _make_option_call(db, call_id="c-opt-1", option_underlying="NIFTY",
                       option_type="CE", option_strike=23000.0,
                       expiry=date(2026, 12, 30),
                       stop_loss=72.65, target_price=290.60):
    """Option BrainCall with STALE proposal-time stop/target — the whole
    point of _open_option is to overwrite these off the fresh premium."""
    c = BrainCall(
        call_id=call_id, article_id=f"a-{call_id}",
        ticker=f"{option_underlying}-{int(option_strike)}-{option_type}",
        direction="BUY",
        entry_price="x", entry_window="now",
        stop_loss=stop_loss, target_price=target_price,
        time_horizon_days=5, reasoning="r",
        tier_depth=1, tier_conflict="Confirmed", conviction=0.85,
        ripple_chain_json="[]", source_news_json="[]", per_asset_snapshot_json="{}",
        thesis_id=str(uuid4()), emit_market_state="open", data_freshness="fresh",
        sector="Commodity", generated_by="option_translation", hour_bucket=12345,
        asset_class="option",
        option_underlying=option_underlying, option_type=option_type,
        option_strike=option_strike, option_expiry=expiry,
        option_lot_size=50, option_lots=1,
    )
    db.add(c); db.commit()
    return c


def test_approve_option_recomputes_levels_off_fresh_premium(in_memory_db, monkeypatch):
    """
    _open_option must recompute stop_loss/target_price off the FRESH
    snapshot premium/delta (via compute_option_levels) BEFORE opening the
    trade — not leave the stale proposal-time levels in place.
    """
    db = in_memory_db
    stale_stop, stale_target = 72.65, 290.60
    call = _make_option_call(db, call_id="c-opt-1", option_underlying="NIFTY",
                              stop_loss=stale_stop, target_price=stale_target)
    prop = _make_pending_proposal(db, call, asset_class="option", entry=180.0)

    fresh_premium = 210.0
    fresh_delta = 0.42
    fresh_snap = OptionSnapshot(
        premium=fresh_premium,
        underlying_spot=23150.0,
        iv=14.5,
        delta=fresh_delta,
        gamma=0.002,
        theta=-1.1,
        vega=3.4,
        oi=125000.0,
        volume=8000.0,
        bid=209.5,
        ask=210.5,
    )
    monkeypatch.setattr(approval, "get_option_snapshot", lambda *a, **k: fresh_snap)
    # Pin ATR so the assertion doesn't depend on live candle data.
    fixed_atr = 0.011
    monkeypatch.setattr(approval, "atr_pct_for_underlying", lambda u: fixed_atr)

    captured = {}
    real_open_option_trade = approval.open_option_trade

    def spy_open_option_trade(db_, call_, premium, lot_size, lots=1,
                               straddle_id=None, snapshot=None):
        # Capture the levels on `call_` at the moment the opener is invoked —
        # proves recompute happens BEFORE opening, not after/instead-of.
        captured["stop_loss"] = call_.stop_loss
        captured["target_price"] = call_.target_price
        return real_open_option_trade(
            db_, call_, premium=premium, lot_size=lot_size, lots=lots,
            straddle_id=straddle_id, snapshot=snapshot,
        )

    monkeypatch.setattr(approval, "open_option_trade", spy_open_option_trade)

    res = approval.approve_proposal(db, prop.proposal_id)

    assert res.ok is True and res.trade_id

    expected_stop, expected_target = compute_option_levels(
        fresh_premium, fresh_delta, fixed_atr,
        fresh_snap.underlying_spot,
    )
    assert captured["stop_loss"] == expected_stop
    assert captured["target_price"] == expected_target
    # Recomputed off the FRESH premium, not the stale proposal-time values.
    assert captured["stop_loss"] != stale_stop
    assert captured["target_price"] != stale_target

    trade = db.query(PaperTrade).filter_by(trade_id=res.trade_id).one()
    assert trade.asset_class == "option"
    assert trade.entry_price == fresh_premium
    assert trade.stop_loss == expected_stop
    assert trade.target_price == expected_target


def test_approve_option_mirrors_open_to_sandbox(in_memory_db, monkeypatch):
    """
    Regression test for the propose->approve refactor: the old emitters
    called paper_broker.mirror_open(trade) right after opening an option
    PaperTrade. That call moved into approval._open_option and must still
    fire on approve, with the trade actually returned by open_option_trade.
    """
    db = in_memory_db
    call = _make_option_call(db, call_id="c-opt-mirror")
    prop = _make_pending_proposal(db, call, asset_class="option", entry=180.0)

    fresh_snap = OptionSnapshot(
        premium=210.0,
        underlying_spot=23150.0,
        iv=14.5,
        delta=0.42,
        gamma=0.002,
        theta=-1.1,
        vega=3.4,
        oi=125000.0,
        volume=8000.0,
        bid=209.5,
        ask=210.5,
    )
    monkeypatch.setattr(approval, "get_option_snapshot", lambda *a, **k: fresh_snap)

    calls = []
    monkeypatch.setattr(approval.paper_broker, "mirror_open", lambda t: calls.append(t))

    res = approval.approve_proposal(db, prop.proposal_id)

    assert res.ok is True and res.trade_id
    trade = db.query(PaperTrade).filter_by(trade_id=res.trade_id).one()
    assert len(calls) == 1
    assert calls[0] is trade


def test_approve_option_rejected_when_snapshot_unavailable(in_memory_db, monkeypatch):
    """No fresh snapshot -> cannot price/open; proposal stays pending."""
    db = in_memory_db
    call = _make_option_call(db, call_id="c-opt-2")
    prop = _make_pending_proposal(db, call, asset_class="option", entry=180.0)
    monkeypatch.setattr(approval, "get_option_snapshot", lambda *a, **k: None)

    res = approval.approve_proposal(db, prop.proposal_id)

    assert res.ok is False
    assert "could not price" in res.reason.lower()
    assert prop.status == "pending"


def test_approve_equity_opens_at_fresh_price(in_memory_db, monkeypatch):
    db = in_memory_db
    monkeypatch.setattr(approval, "get_close_price", lambda t: 250.0)
    call = _make_equity_call(db, call_id="c1", stop_loss=240.0, target_price=270.0)
    prop = _make_pending_proposal(db, call, asset_class="equity", entry=248.0)
    res = approval.approve_proposal(db, prop.proposal_id)
    assert res.ok and res.trade_id
    t = db.query(PaperTrade).filter_by(trade_id=res.trade_id).one()
    assert t.status == "open" and t.entry_price == 250.0
    assert prop.status == "approved" and prop.resulting_trade_id == res.trade_id


def test_approve_blocked_when_no_slots(in_memory_db, monkeypatch):
    db = in_memory_db
    monkeypatch.setattr(approval, "MAX_OPEN_TRADES", 0)
    call = _make_equity_call(db, call_id="c1")
    prop = _make_pending_proposal(db, call, asset_class="equity", entry=100.0)
    res = approval.approve_proposal(db, prop.proposal_id)
    assert res.ok is False and "cap" in res.reason.lower()
    assert prop.status == "pending"  # not consumed


def test_reject_marks_rejected(in_memory_db):
    db = in_memory_db
    call = _make_equity_call(db, call_id="c1")
    prop = _make_pending_proposal(db, call, asset_class="equity", entry=100.0)
    assert approval.reject_proposal(db, prop.proposal_id) is True
    assert prop.status == "rejected"


# --- Capital cash gate + daily new-trade throttle -----------------------------

from datetime import datetime  # noqa: E402


def _seed_open_trade(db, i, notional, opened_at):
    db.add(PaperTrade(
        trade_id=f"seed{i}", call_id=f"seedcall{i}", ticker="X.NS",
        direction="BUY", status="open", asset_class="equity",
        entry_price=100.0, quantity=notional / 100.0, notional_inr=notional,
        opened_at=opened_at,
    ))


def test_cash_gate_blocks_when_capital_deployed(in_memory_db, monkeypatch):
    """No new trade once deployed capital + one max-notional slot exceeds capital."""
    db = in_memory_db
    monkeypatch.setattr(approval, "CAPITAL_INR", 1_000_000.0)
    monkeypatch.setattr(approval, "MAX_TRADE_VALUE_INR", 50_000.0)
    monkeypatch.setattr(approval, "get_close_price", lambda t: 250.0)
    # 10 old trades summing to ₹9.6L invested → 9.6L + 0.5L > 10L → blocked
    old = datetime(2020, 1, 1)
    for i in range(10):
        _seed_open_trade(db, i, 96_000.0, old)
    db.commit()

    call = _make_equity_call(db, call_id="cnew")
    prop = _make_pending_proposal(db, call, asset_class="equity", entry=100.0)
    res = approval.approve_proposal(db, prop.proposal_id)
    assert res.ok is False and "capital" in res.reason.lower()
    assert prop.status == "pending"


def test_daily_cap_blocks_after_limit(in_memory_db, monkeypatch):
    """Once the daily new-trade cap is hit, further approvals are blocked."""
    db = in_memory_db
    monkeypatch.setattr(approval, "MAX_NEW_TRADES_PER_DAY", 3)
    monkeypatch.setattr(approval, "CAPITAL_INR", 1_000_000.0)
    monkeypatch.setattr(approval, "MAX_TRADE_VALUE_INR", 50_000.0)
    monkeypatch.setattr(approval, "get_close_price", lambda t: 250.0)
    now = datetime.utcnow()
    for i in range(3):  # 3 opened today, cap is 3
        _seed_open_trade(db, i, 1_000.0, now)
    db.commit()

    call = _make_equity_call(db, call_id="cnew")
    prop = _make_pending_proposal(db, call, asset_class="equity", entry=100.0)
    res = approval.approve_proposal(db, prop.proposal_id)
    assert res.ok is False and "daily" in res.reason.lower()
    assert prop.status == "pending"


def test_daily_cap_disabled_when_zero(in_memory_db, monkeypatch):
    """MAX_NEW_TRADES_PER_DAY <= 0 disables the daily throttle — capital only."""
    db = in_memory_db
    monkeypatch.setattr(approval, "MAX_NEW_TRADES_PER_DAY", 0)  # unlimited/day
    monkeypatch.setattr(approval, "CAPITAL_INR", 1_000_000.0)
    monkeypatch.setattr(approval, "MAX_TRADE_VALUE_INR", 50_000.0)
    monkeypatch.setattr(approval, "get_close_price", lambda t: 250.0)
    now = datetime.utcnow()
    for i in range(30):  # 30 already opened TODAY, tiny notional
        _seed_open_trade(db, i, 1_000.0, now)
    db.commit()

    call = _make_equity_call(db, call_id="cnew", stop_loss=240.0, target_price=270.0)
    prop = _make_pending_proposal(db, call, asset_class="equity", entry=248.0)
    res = approval.approve_proposal(db, prop.proposal_id)
    assert res.ok is True and res.trade_id  # no daily limit → opens on capital alone


def test_allows_more_than_ten_concurrent_when_capital_and_daily_ok(in_memory_db, monkeypatch):
    """Trade count is no longer the limit: >10 concurrent is fine within capital."""
    db = in_memory_db
    monkeypatch.setattr(approval, "MAX_NEW_TRADES_PER_DAY", 100)
    monkeypatch.setattr(approval, "CAPITAL_INR", 1_000_000.0)
    monkeypatch.setattr(approval, "MAX_TRADE_VALUE_INR", 50_000.0)
    monkeypatch.setattr(approval, "get_close_price", lambda t: 250.0)
    old = datetime(2020, 1, 1)
    for i in range(12):  # 12 already open (past the old 10 cap), tiny notional
        _seed_open_trade(db, i, 1_000.0, old)
    db.commit()

    call = _make_equity_call(db, call_id="cnew", stop_loss=240.0, target_price=270.0)
    prop = _make_pending_proposal(db, call, asset_class="equity", entry=248.0)
    res = approval.approve_proposal(db, prop.proposal_id)
    assert res.ok is True and res.trade_id  # 13th trade opens fine


def test_book_holds_many_small_trades_with_10k_reservation(in_memory_db, monkeypatch):
    """
    Discriminates the shrunk ₹10k reservation from the old ₹2L one.

    Seed 85 open trades x ₹10k = ₹8.5L invested against ₹10L capital, so:
      - old ₹2L reservation:  850k + 200k = 1.05M > 1M  -> blocked
      - new ₹10k reservation: 850k +  10k = 860k <= 1M  -> admitted
    At the old test's ₹2L-invested seed, even the OLD reservation would have
    passed (400k < 1M), so it never proved the fix. This seed sits exactly on
    the boundary where only the shrunk reservation clears the gate.
    """
    db = in_memory_db
    monkeypatch.setattr(approval, "MAX_NEW_TRADES_PER_DAY", 0)      # daily cap off
    monkeypatch.setattr(approval, "CAPITAL_INR", 1_000_000.0)
    monkeypatch.setattr(approval, "get_close_price", lambda t: 250.0)
    old = datetime(2020, 1, 1)
    for i in range(85):  # 85 open x ₹10k = ₹8.5L deployed
        _seed_open_trade(db, i, 10_000.0, old)
    db.commit()

    # Assertion B (the discriminator) first, so the trade opened by
    # Assertion A doesn't shift invested capital out from under this check.
    # Same ₹8.5L invested state, but under the OLD ₹2L reservation -> blocked.
    monkeypatch.setattr(approval, "MAX_TRADE_VALUE_INR", 200_000.0)
    call_block = _make_equity_call(db, call_id="cnew-block", stop_loss=240.0, target_price=270.0)
    prop_block = _make_pending_proposal(db, call_block, asset_class="equity", entry=248.0)
    res_block = approval.approve_proposal(db, prop_block.proposal_id)
    assert res_block.ok is False and "capital" in res_block.reason.lower()

    # Same ₹8.5L invested state, but under the NEW ₹10k reservation -> admitted.
    monkeypatch.setattr(approval, "MAX_TRADE_VALUE_INR", 10_000.0)
    call_admit = _make_equity_call(db, call_id="cnew-admit", stop_loss=240.0, target_price=270.0)
    prop_admit = _make_pending_proposal(db, call_admit, asset_class="equity", entry=248.0)
    res_admit = approval.approve_proposal(db, prop_admit.proposal_id)
    assert res_admit.ok is True and res_admit.trade_id
