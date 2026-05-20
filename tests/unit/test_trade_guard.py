"""Tests for src/notifier/trade_guard.py.

The trade_guard enforces a hard rule: a paper trade may not open without
both stop_loss and target_price set. Rejections are buffered in-process
and flushed as a single summary email per job run.
"""
import pytest

from src.notifier import trade_guard
from src.notifier.trade_guard import (
    MissingExitLevelsError,
    flush_rejections,
    record_rejection,
    validate_exit_levels,
)


@pytest.fixture(autouse=True)
def _clear_rejection_buffer():
    """Tests share module state — clear before and after each test."""
    trade_guard._REJECTIONS.clear()
    yield
    trade_guard._REJECTIONS.clear()


# --------------------------------------------------------------------------- #
# validate_exit_levels
# --------------------------------------------------------------------------- #

def test_validate_passes_when_both_set():
    validate_exit_levels(stop_loss=100.0, target_price=120.0)


def test_validate_raises_when_stop_loss_missing():
    with pytest.raises(MissingExitLevelsError) as exc:
        validate_exit_levels(stop_loss=None, target_price=120.0)
    assert exc.value.stop_loss is None
    assert exc.value.target_price == 120.0


def test_validate_raises_when_target_price_missing():
    with pytest.raises(MissingExitLevelsError) as exc:
        validate_exit_levels(stop_loss=100.0, target_price=None)
    assert exc.value.stop_loss == 100.0
    assert exc.value.target_price is None


def test_validate_raises_when_both_missing():
    with pytest.raises(MissingExitLevelsError):
        validate_exit_levels(stop_loss=None, target_price=None)


# --------------------------------------------------------------------------- #
# record_rejection + flush_rejections
# --------------------------------------------------------------------------- #

def test_record_rejection_appends_to_buffer():
    record_rejection(
        asset_class="equity",
        ticker="TCS.NS",
        reason="stop_loss=None",
        context={"call_id": "c1"},
    )
    assert len(trade_guard._REJECTIONS) == 1
    entry = trade_guard._REJECTIONS[0]
    assert entry["asset_class"] == "equity"
    assert entry["ticker"] == "TCS.NS"
    assert entry["reason"] == "stop_loss=None"
    assert entry["context"] == {"call_id": "c1"}


def test_flush_no_email_when_buffer_empty(monkeypatch):
    sent = []
    monkeypatch.setattr(
        "src.notifier.trade_guard.send_html_email",
        lambda subject, html_body, text_body: sent.append(subject),
    )
    flush_rejections(job_name="mark_to_market")
    assert sent == []


def test_flush_sends_one_email_with_all_rejections(monkeypatch):
    captured = {}
    def fake_send(subject, html_body, text_body):
        captured["subject"] = subject
        captured["html"] = html_body
        captured["text"] = text_body
    monkeypatch.setattr(
        "src.notifier.trade_guard.send_html_email", fake_send,
    )

    record_rejection(asset_class="option", ticker="NIFTY-23500-CE",
                     reason="stop_loss=None", context={"call_id": "c1"})
    record_rejection(asset_class="equity", ticker="TCS.NS",
                     reason="target_price=None", context={"call_id": "c2"})

    flush_rejections(job_name="instant_emit")

    assert "instant_emit" in captured["subject"]
    assert "2" in captured["subject"]  # 2 rejections
    assert "NIFTY-23500-CE" in captured["text"]
    assert "TCS.NS" in captured["text"]
    assert "stop_loss=None" in captured["text"]
    assert "target_price=None" in captured["text"]


def test_flush_clears_buffer_after_send(monkeypatch):
    monkeypatch.setattr(
        "src.notifier.trade_guard.send_html_email",
        lambda *a, **k: None,
    )
    record_rejection(asset_class="equity", ticker="X.NS",
                     reason="stop_loss=None", context={})
    flush_rejections(job_name="j")
    assert trade_guard._REJECTIONS == []


def test_flush_swallows_smtp_errors(monkeypatch, caplog):
    """A failed email send must never crash the calling job."""
    def boom(*a, **k):
        raise RuntimeError("SMTP down")
    monkeypatch.setattr(
        "src.notifier.trade_guard.send_html_email", boom,
    )
    record_rejection(asset_class="equity", ticker="X.NS",
                     reason="stop_loss=None", context={})
    # Should not raise
    flush_rejections(job_name="j")
    # Buffer should still be cleared even on email failure
    assert trade_guard._REJECTIONS == []
