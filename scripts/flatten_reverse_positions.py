"""
One-off: flatten REVERSE positions opened with long-shaped exit levels.

Why this must run BEFORE the fixed ledger goes live
---------------------------------------------------
REVERSE is priced as a short (`ledger._pnl_inr`) but `evaluate_exit` used to
ignore it, so these positions were opened with a stop BELOW entry and a target
ABOVE it — the layout for a long. Once REVERSE is exited as a short, the very
first mark evaluates:

    current_price >= stop_loss        # short stop test

which is true immediately for a stop sitting below the market, closing the
trade AT that stop. For a short, an exit below entry is a PROFIT — so every one
of these would book a fabricated gain on a position that is actually losing.

Closing at the live price instead books what each position is really worth.
The status is "closed_reverse_bugfix", which is deliberately absent from
performance_report.CLOSED_STATUSES so the cleanup does not pollute the
strategy scorecard.

Usage:
    python -m scripts.flatten_reverse_positions            # dry run (default)
    python -m scripts.flatten_reverse_positions --apply    # actually close
"""
import argparse
import logging
import sys

from src.data.database import PaperTrade, SessionLocal
from src.notifier.price_fetcher import get_close_price
from src.notifier.ledger import PaperTradeLedger


logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger(__name__)


def _exit_price(trade: PaperTrade) -> float | None:
    """Live close, falling back to the last marked price.

    The fallback matters when this runs outside market hours or on a stale
    Upstox token — the last mark is still an observed price, whereas the
    stored stop is not.
    """
    price = get_close_price(trade.ticker)
    if price is not None and price > 0:
        return price
    if trade.current_price and trade.current_price > 0:
        logger.warning("  %s: no live price, using last mark %.2f",
                       trade.ticker, trade.current_price)
        return trade.current_price
    return None


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true",
                    help="actually close the positions (default: dry run)")
    args = ap.parse_args(argv[1:])

    db = SessionLocal()
    try:
        trades = (db.query(PaperTrade)
                    .filter(PaperTrade.status == "open",
                            PaperTrade.direction == "REVERSE")
                    .order_by(PaperTrade.opened_at)
                    .all())
        if not trades:
            logger.info("No open REVERSE positions. Nothing to do.")
            return 0

        ledger = PaperTradeLedger(db)
        total = 0.0
        skipped = 0
        logger.info(f"{'TICKER':<18}{'ENTRY':>10}{'EXIT':>10}"
                    f"{'P&L':>12}{'NOTIONAL':>12}")
        logger.info("-" * 62)

        for t in trades:
            price = _exit_price(t)
            if price is None:
                logger.warning("  %s: no price available — LEFT OPEN", t.ticker)
                skipped += 1
                continue
            # Short P&L: profit when the price fell below entry.
            pnl = (t.entry_price - price) * t.quantity
            total += pnl
            logger.info(f"{t.ticker:<18}{t.entry_price:>10.2f}{price:>10.2f}"
                        f"{pnl:>12,.0f}{t.notional_inr or 0:>12,.0f}")
            if args.apply:
                ledger.close_for_level_bugfix(t, current_price=price)

        logger.info("-" * 62)
        note = "" if args.apply else "   (DRY RUN — nothing written)"
        logger.info(f"{len(trades) - skipped} positions, "
                    f"realised P&L {total:,.0f} INR{note}")
        if skipped:
            logger.warning("%d position(s) left open for want of a price.",
                           skipped)
        if args.apply:
            db.commit()
            logger.info("Committed.")
        else:
            logger.info("Re-run with --apply to close these.")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
