"""One-time: flatten all open EQUITY paper trades for the sizing-model reset.

Closes each open equity trade at its current price via
PaperTradeLedger.close_for_model_reset (status "closed_model_reset", excluded
from the scorecard). Idempotent — re-running is a no-op once nothing is open.
Non-equity open trades are left untouched and reported.

Usage:  python -m scripts.realise_open_positions
"""
from src.data.database import PaperTrade, SessionLocal
from src.notifier.ledger import PaperTradeLedger
from src.notifier.price_fetcher import get_close_price


def main() -> None:
    db = SessionLocal()
    try:
        ledger = PaperTradeLedger(db)
        open_trades = db.query(PaperTrade).filter_by(status="open").all()
        closed = 0
        for t in open_trades:
            if (t.asset_class or "equity") != "equity":
                print(f"SKIP {t.ticker}: non-equity ({t.asset_class}) — close manually")
                continue
            price = get_close_price(t.ticker)
            if price is None or price <= 0:
                print(f"SKIP {t.ticker}: no price")
                continue
            ledger.close_for_model_reset(t, price)
            print(f"CLOSED {t.ticker} @ {price:.2f}  pnl={t.realized_pnl_inr:.0f}")
            closed += 1
        print(f"done: {closed} closed, {len(open_trades) - closed} skipped")
    finally:
        db.close()


if __name__ == "__main__":
    main()
