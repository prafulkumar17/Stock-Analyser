"""Fit the option stop/target multipliers against realised trade outcomes.

Reads closed option trades that have recorded excursions (mfe_inr / mae_inr)
and reports what levels._STOP_MULTIPLIER / _TARGET_MULTIPLIER should be, in the
same "fraction of one daily move" unit they already use.

Reports only — it never edits the multipliers. Applying a change is a risk
decision, and the numbers below are the evidence for making it.

Usage:  python -m scripts.calibrate_option_multipliers
        python -m scripts.calibrate_option_multipliers --since 2026-07-29
"""
import argparse
from datetime import date, datetime

from src.analysis.option_calibration import MIN_TRADES, calibrate
from src.data.database import PaperTrade, SessionLocal


# Trades opened before the delta-leverage fix carry stops from the old formula
# (~0.8% wide), which do not encode a daily move and would poison the fit.
_FIX_DATE = date(2026, 7, 29)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", type=lambda s: datetime.strptime(s, "%Y-%m-%d").date(),
                    default=_FIX_DATE,
                    help="only trades opened on/after this date (default: the "
                         "date the delta-leverage formula landed)")
    args = ap.parse_args()

    db = SessionLocal()
    try:
        trades = (db.query(PaperTrade)
                    .filter(PaperTrade.asset_class == "option",
                            PaperTrade.status.like("closed%"),
                            PaperTrade.opened_at >= datetime.combine(
                                args.since, datetime.min.time()))
                    .all())
        r = calibrate(trades)

        print(f"closed option trades since {args.since}: {len(trades)}")
        print(f"usable (with excursions + an un-floored stop): {r.n}")
        if r.outcome_counts:
            print("\noutcome mix:")
            for status, n in r.outcome_counts.most_common():
                print(f"  {status:<20} {n:>4}  ({n / r.n * 100:.0f}%)")
        if r.n:
            print(f"\nrealised excursions, in daily-move units:")
            print(f"  median favourable (MFE) {r.median_mfe_units:+.2f}")
            print(f"  median adverse    (MAE) {r.median_mae_units:+.2f}")
            print(f"  winners {r.n_winners}/{r.n}")

        print(f"\n{'multiplier':<12} {'current':>9} {'suggested':>11}")
        print("-" * 34)
        sug_s = f"{r.suggested_stop_mult:.2f}" if r.suggested_stop_mult else "-"
        sug_t = f"{r.suggested_target_mult:.2f}" if r.suggested_target_mult else "-"
        print(f"{'stop':<12} {r.current_stop_mult:>9.2f} {sug_s:>11}")
        print(f"{'target':<12} {r.current_target_mult:>9.2f} {sug_t:>11}")

        for note in r.notes:
            print(f"\nnote: {note}")
        if r.enough_data:
            print(f"\nEdit _STOP_MULTIPLIER / _TARGET_MULTIPLIER in "
                  f"src/options/levels.py to apply.")
        else:
            print(f"\nNeed {MIN_TRADES} usable trades before these numbers "
                  f"mean anything. Re-run in a few days.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
