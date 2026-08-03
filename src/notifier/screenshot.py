"""
Headless capture of the portfolio dashboard.

Why a separate module runnable as __main__: Playwright's sync API refuses to
run inside a thread that owns an asyncio event loop, and the scheduler is
embedded in the uvicorn process. Driving a browser in-process would also put
a browser hang or crash inside the scheduler thread of a live trading server.
So portfolio_snapshot_job shells out to this module and enforces a timeout —
whatever the browser does, it cannot take the trading loop with it.

    python -m src.notifier.screenshot <url> <out.png>

Exit code 0 on success, 1 on any failure (with the reason on stderr).
"""
import logging
import sys

logger = logging.getLogger(__name__)


# Matches the dashboard's own 30s auto-refresh cadence — the page is fully
# painted well inside this, but a cold Vite dev-server start can be slow.
NAV_TIMEOUT_MS = 60_000

# The dashboard lands on Portfolio > Holdings by default, so no clicking is
# needed. We wait for a real data row rather than a fixed sleep, then settle
# briefly for number formatting and the summary tiles.
HOLDINGS_ROW_SELECTOR = "table tr"
SETTLE_MS = 3_000

# Retina capture of the summary tiles plus the top holdings — the crop the
# dashboard shows above the fold. Full-page would be ~9000px tall with 85
# positions and unreadable on a phone.
VIEWPORT_WIDTH = 1600
VIEWPORT_HEIGHT = 1200
DEVICE_SCALE = 2


def capture_portfolio_png(url: str, out_path: str) -> bool:
    """
    Screenshot the portfolio dashboard to `out_path`. Returns True on success.

    Never raises — the caller is a scheduled job that must not fail because a
    browser or a dev server misbehaved.
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        logger.error(
            "[screenshot] playwright not installed in this interpreter; "
            "run: python -m pip install playwright && python -m playwright "
            "install chromium"
        )
        return False

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            try:
                page = browser.new_page(
                    viewport={"width": VIEWPORT_WIDTH, "height": VIEWPORT_HEIGHT},
                    device_scale_factor=DEVICE_SCALE,
                )
                page.goto(url, wait_until="networkidle", timeout=NAV_TIMEOUT_MS)
                page.wait_for_selector(HOLDINGS_ROW_SELECTOR,
                                       timeout=NAV_TIMEOUT_MS)
                page.wait_for_timeout(SETTLE_MS)
                page.screenshot(path=out_path, full_page=False)
            finally:
                browser.close()
        return True
    except Exception as e:
        logger.error("[screenshot] capture failed for %s: %s", url, e)
        return False


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(f"usage: python -m {__name__} <url> <out.png>", file=sys.stderr)
        return 1
    logging.basicConfig(level=logging.INFO)
    ok = capture_portfolio_png(argv[1], argv[2])
    if not ok:
        print("capture failed", file=sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
