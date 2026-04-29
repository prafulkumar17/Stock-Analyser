# Follow-up: MCX commodity spot pricing gap

**Date discovered:** 2026-04-29
**Severity:** silent data loss — affects every commodity-spot brain signal

## Symptom

Today's live brain dryrun emitted `BUY MCX_CRUDE @ conviction 0.80` (tier 1) from
the UAE/OPEC+ news. When `instant_emit_job` ran, the call was **silently dropped**:

```
HTTP Error 404: Quote not found for symbol: MCX_CRUDE
no price for MCX_CRUDE; skipping
```

No paper trade was opened. Excel ledger has no record. The high-conviction
commodity signal was effectively lost.

## Root cause

`src.notifier.price_fetcher.get_close_price` uses `yfinance`, which has no
mapping for MCX symbols (`MCX_CRUDE`, `MCX_GOLD`, etc.). The instant_emit_job
treats "no price" as a skip, not an error.

The brain itself happily reasons about commodities (the ripple_expander's
system prompt explicitly suggests `MCX_CRUDE` / `MCX_GOLD` as valid asset hints)
but the downstream pricing layer can't resolve them.

## Why this isn't already solved

Phase 4b-iii built `src.broker.upstox_client` for **option chains** (instrument
keys like `MCX_FO|Goldm`). That code path is only used by
`option_translation_job` and `commodity_option_emit_job` for buying *options on*
MCX commodities — not for getting the spot price of the commodity itself.

Spot pricing for MCX is a separate concern that hasn't been wired.

## Possible fixes (sketch — not designed yet)

1. **Map MCX_GOLD/MCX_CRUDE → Upstox spot instrument keys** in `get_close_price`,
   delegate to `upstox_client.get_spot()`. Already have the broker integration.
2. **Source from MCX website / commodity REST APIs** (free but unstable).
3. **Translate commodity brain calls into MCX option trades only** — never open
   spot paper trades for commodities, route them through the options pipeline.
   (Closest to current architecture; loses spot-direction signals.)

Option 1 is most aligned with existing infrastructure, assuming Upstox v2 exposes
MCX spot quotes (needs verification — the instrument-key namespace `MCX_FO` is
futures, MCX spot uses different keys).

## Until then

Commodity spot brain signals are a silent dead end. Worth either:
- Logging a louder warning so they show up in scheduler run summaries
- Or rejecting them at the brain level (universe filter strips MCX_*) so they
  don't even emit

## Related

- Phase 4b-iii: built MCX option chain fetching via Upstox
- `tests/integration/test_phase4biii_e2e.py` — ends-to-end on the option path
- Today's live dryrun: `tmp_live_brain.py` (uncommitted), the trigger for finding this
