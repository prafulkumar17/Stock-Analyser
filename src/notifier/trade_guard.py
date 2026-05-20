"""
Hard guard: a paper trade may not open without both stop_loss and target_price.

Why: positions without an exit plan can bleed silently (e.g. NIFTY 23500 CE
losing 30% with no stop). The system enforces stop+target at the insert
chokepoint instead of relying on per-asset ratio rules.

How to use:
- Openers call `validate_exit_levels(stop, target)` before constructing the
  PaperTrade. Missing values raise `MissingExitLevelsError`.
- Openers catch the exception, call `record_rejection(...)`, and return None.
- Each job calls `flush_rejections(job_name)` in its finally block to send
  one summary email per run.
"""
import logging
from typing import Any, Optional

from src.notifier.email_sender import send_html_email


logger = logging.getLogger(__name__)


class MissingExitLevelsError(Exception):
    """Raised when a paper trade is opened without stop_loss + target_price."""

    def __init__(self, stop_loss: Optional[float], target_price: Optional[float]):
        self.stop_loss = stop_loss
        self.target_price = target_price
        missing = []
        if stop_loss is None:
            missing.append("stop_loss")
        if target_price is None:
            missing.append("target_price")
        super().__init__(f"missing: {', '.join(missing)}")


# Process-level rejection buffer. Flushed by each job's finally block.
_REJECTIONS: list[dict[str, Any]] = []


def validate_exit_levels(
    stop_loss: Optional[float], target_price: Optional[float],
) -> None:
    """Raise MissingExitLevelsError unless both stop_loss and target_price are set."""
    if stop_loss is None or target_price is None:
        raise MissingExitLevelsError(stop_loss, target_price)


def record_rejection(
    *, asset_class: str, ticker: str, reason: str, context: dict[str, Any],
) -> None:
    """Append a rejection entry to the process-level buffer."""
    _REJECTIONS.append({
        "asset_class": asset_class,
        "ticker": ticker,
        "reason": reason,
        "context": context,
    })


def flush_rejections(job_name: str) -> None:
    """If any rejections have been recorded, send a single summary email and clear."""
    if not _REJECTIONS:
        return

    rejections = list(_REJECTIONS)
    _REJECTIONS.clear()

    n = len(rejections)
    subject = f"[trade-guard] {n} trade(s) rejected during {job_name}"

    text_lines = [
        f"{n} paper trade(s) rejected during {job_name} — missing stop_loss/target_price.",
        "",
    ]
    rows_html = []
    for r in rejections:
        text_lines.append(
            f"  {r['asset_class']:<10} {r['ticker']:<25} {r['reason']}  ctx={r['context']}"
        )
        rows_html.append(
            f"<tr><td>{r['asset_class']}</td><td>{r['ticker']}</td>"
            f"<td>{r['reason']}</td><td><pre>{r['context']}</pre></td></tr>"
        )

    html_body = (
        f"<h3>{subject}</h3>"
        "<table border=1 cellpadding=4>"
        "<tr><th>asset_class</th><th>ticker</th><th>reason</th><th>context</th></tr>"
        f"{''.join(rows_html)}"
        "</table>"
    )
    text_body = "\n".join(text_lines)

    try:
        send_html_email(subject, html_body, text_body)
    except Exception as e:
        logger.exception(f"trade_guard: failed to send rejection email: {e}")
