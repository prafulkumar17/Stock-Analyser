"""One-time: flatten all open OPTION paper trades at the current premium.

Closes each open option trade via ledger_helpers.close_option_manually
(status "closed_manual", excluded from the strategy scorecard). Idempotent —
re-running is a no-op once nothing is open. Non-option trades are untouched.

Pricing: prefers a live chain quote; falls back to the last mark-to-market
price when the chain is unreachable (e.g. outside market hours). The source is
printed per trade so the fill is auditable.

Usage:  python -m scripts.close_open_options            # close them
        python -m scripts.close_open_options --dry-run  # just show the plan
"""
import argparse
from typing import Optional

from src.data.database import PaperTrade, SessionLocal
from src.options.chain_fetcher import get_option_premium
from src.options.ledger_helpers import close_option_manually


def _exit_premium(t: PaperTrade) -> tuple[Optional[float], str]:
    """(premium, source) for closing this trade. (None, reason) if unpriceable."""
    try:
        live = get_option_premium(
            t.option_underlying, t.option_strike, t.option_expiry, t.option_type,
        )
    except Exception as e:  # chain unreachable / auth expired
        live = None
        print(f"  note: live quote failed ({e}); using last mark")
    if live is not None and live > 0:
        return live, "live chain"
    if t.current_price is not None and t.current_price > 0:
        return t.current_price, f"last mark @ {t.last_marked_at}"
    return None, "no price available"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true",
                    help="print what would be closed without writing")
    args = ap.parse_args()

    db = SessionLocal()
    try:
        open_options = db.query(PaperTrade).filter_by(
            status="open", asset_class="option").all()
        if not open_options:
            print("no open option trades")
            return

        closed = 0
        total_pnl = 0.0
        for t in open_options:
            premium, source = _exit_premium(t)
            label = (f"{t.option_underlying} {t.option_strike:.0f} {t.option_type} "
                     f"exp {t.option_expiry}")
            if premium is None:
                print(f"SKIP   {label}: {source}")
                continue
            pnl = (premium - t.entry_price) * t.quantity
            if args.dry_run:
                print(f"WOULD  {label} @ {premium:.2f} ({source})  "
                      f"entry {t.entry_price:.2f}  pnl={pnl:+,.0f}")
                continue
            if close_option_manually(db, t, exit_premium=premium):
                print(f"CLOSED {label} @ {premium:.2f} ({source})  "
                      f"entry {t.entry_price:.2f}  pnl={t.realized_pnl_inr:+,.0f}")
                closed += 1
                total_pnl += t.realized_pnl_inr
            else:
                print(f"SKIP   {label}: already {t.status}")

        if args.dry_run:
            print(f"dry-run: {len(open_options)} open option trades")
        else:
            print(f"done: {closed} closed, realised P&L {total_pnl:+,.0f}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
