# tests/unit/test_trade_proposal_model.py
from datetime import datetime
from src.data.database import TradeProposal

def test_trade_proposal_defaults(in_memory_db):
    db = in_memory_db
    p = TradeProposal(
        proposal_id="p1", call_id="c1", asset_class="option",
        ticker="NIFTY", direction="BUY", proposed_entry_price=100.0,
        proposed_stop=80.0, proposed_target=130.0,
        instrument_summary="NIFTY 24000 CE 25-Jul",
        created_at=datetime.utcnow(), expires_at=datetime.utcnow(),
    )
    db.add(p); db.commit()
    got = db.query(TradeProposal).filter_by(proposal_id="p1").one()
    assert got.status == "pending"
    assert got.resulting_trade_id is None
