"""Tests for the 5-sheet token usage Excel report writer."""
import os
import tempfile
from datetime import datetime
from unittest.mock import MagicMock


def _make_row(agent, purpose, ticker, asset_class, provider, model,
              prompt, completion, cost, signal_ts=None):
    r = MagicMock()
    r.created_at = datetime(2026, 5, 15, 4, 30, 0)  # UTC
    r.agent_name = agent
    r.call_purpose = purpose
    r.ticker = ticker
    r.asset_class = asset_class
    r.provider = provider
    r.model = model
    r.prompt_tokens = prompt
    r.completion_tokens = completion
    r.total_tokens = prompt + completion
    r.cost_usd = cost
    r.signal_timestamp = signal_ts
    return r


SAMPLE_ROWS = [
    _make_row("decision_agent", "stock decision", "RELIANCE", "NSE",
              "gemini", "gemini-2.5-flash-lite", 400, 150, 0.0001,
              signal_ts=datetime(2026, 5, 15, 4, 30, 0)),
    _make_row("fundamental_agent", "fundamental summary", "RELIANCE", "NSE",
              "openrouter", "deepseek", 200, 80, 0.0,
              signal_ts=datetime(2026, 5, 15, 4, 30, 0)),
    _make_row("ripple_expander", "3-tier ripple graph expansion", "", "",
              "gemini", "gemini-2.5-flash-lite", 300, 200, 0.00012),
]


def test_report_writer_creates_file_with_five_sheets():
    from src.notifier.token_usage_report_writer import write_token_usage_report
    from openpyxl import load_workbook

    with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as f:
        path = f.name

    try:
        write_token_usage_report(SAMPLE_ROWS, path)
        wb = load_workbook(path)
        sheet_names = wb.sheetnames
        assert "Call Log" in sheet_names
        assert "Trade Attribution" in sheet_names
        assert "Analysis Runs" in sheet_names
        assert "Agent Summary" in sheet_names
        assert "Daily Totals" in sheet_names
    finally:
        os.unlink(path)


def test_call_log_sheet_has_correct_row_count():
    from src.notifier.token_usage_report_writer import write_token_usage_report
    from openpyxl import load_workbook

    with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as f:
        path = f.name

    try:
        write_token_usage_report(SAMPLE_ROWS, path)
        wb = load_workbook(path)
        ws = wb["Call Log"]
        data_rows = [r for r in ws.iter_rows(min_row=2, values_only=True)
                     if any(c is not None for c in r)]
        assert len(data_rows) == 3
    finally:
        os.unlink(path)


def test_agent_summary_has_correct_agents():
    from src.notifier.token_usage_report_writer import write_token_usage_report
    from openpyxl import load_workbook

    with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as f:
        path = f.name

    try:
        write_token_usage_report(SAMPLE_ROWS, path)
        wb = load_workbook(path)
        ws = wb["Agent Summary"]
        agents = [ws.cell(row=r, column=1).value for r in range(2, ws.max_row + 1)
                  if ws.cell(row=r, column=1).value]
        assert "decision_agent" in agents
        assert "fundamental_agent" in agents
        assert "ripple_expander" in agents
    finally:
        os.unlink(path)


def test_daily_totals_sheet_has_provider_rows():
    from src.notifier.token_usage_report_writer import write_token_usage_report
    from openpyxl import load_workbook

    with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as f:
        path = f.name

    try:
        write_token_usage_report(SAMPLE_ROWS, path)
        wb = load_workbook(path)
        ws = wb["Daily Totals"]
        providers = [ws.cell(row=r, column=1).value for r in range(1, ws.max_row + 1)
                     if ws.cell(row=r, column=1).value]
        assert "gemini" in providers or "openrouter" in providers
    finally:
        os.unlink(path)


def test_write_is_atomic_no_half_written_file():
    from src.notifier.token_usage_report_writer import write_token_usage_report

    with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as f:
        path = f.name
    os.unlink(path)

    try:
        write_token_usage_report(SAMPLE_ROWS, path)
        assert os.path.exists(path)
        assert not os.path.exists(path + ".tmp")
    finally:
        if os.path.exists(path):
            os.unlink(path)
