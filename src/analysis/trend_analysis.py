"""
Trend Analysis — evaluates long-term market structure.
Computes 5-year CAGR, historical volatility, drawdowns, and trend direction.
"""
import pandas as pd
import numpy as np


def compute_trend_analysis(df: pd.DataFrame) -> dict:
    """
    Perform long-term trend analysis on historical price data.

    Args:
        df: DataFrame with columns: date, open, high, low, close, volume

    Returns:
        dict with trend metrics
    """
    if df.empty or len(df) < 50:
        return {"error": "Insufficient data for trend analysis"}

    closes = df["close"]

    result = {}

    # --- 5-Year CAGR ---
    # Use the available data range
    start_price = closes.iloc[0]
    end_price = closes.iloc[-1]
    n_days = len(closes)
    n_years = n_days / 252  # Trading days per year

    if start_price > 0 and n_years > 0:
        cagr = ((end_price / start_price) ** (1 / n_years) - 1) * 100
        result["cagr_5y"] = round(cagr, 2)
    else:
        result["cagr_5y"] = None

    # --- Historical Volatility (annualized) ---
    daily_returns = closes.pct_change().dropna()
    volatility = daily_returns.std() * np.sqrt(252) * 100  # As percentage
    result["historical_volatility"] = round(volatility, 2)

    # --- Maximum Drawdown ---
    cumulative_max = closes.cummax()
    drawdown = (closes - cumulative_max) / cumulative_max
    max_drawdown = drawdown.min() * 100  # As percentage
    result["max_drawdown"] = round(max_drawdown, 2)

    # --- Major Drawdowns (> 10%) ---
    significant_drawdowns = []
    in_drawdown = False
    dd_start = None

    for i in range(len(drawdown)):
        if drawdown.iloc[i] < -0.10 and not in_drawdown:
            in_drawdown = True
            dd_start = i
        elif drawdown.iloc[i] >= -0.02 and in_drawdown:
            in_drawdown = False
            if dd_start is not None:
                dd_depth = drawdown.iloc[dd_start:i].min() * 100
                significant_drawdowns.append(round(dd_depth, 2))

    result["major_drawdowns_count"] = len(significant_drawdowns)

    # --- Trend Direction ---
    # Compare 50-day MA vs 200-day MA and price position
    if len(closes) >= 200:
        sma_50 = closes.rolling(50).mean().iloc[-1]
        sma_200 = closes.rolling(200).mean().iloc[-1]
        current = closes.iloc[-1]

        if sma_50 > sma_200 and current > sma_50:
            result["trend_direction"] = "Strong Uptrend"
            result["trend_strength"] = "Strong"
        elif sma_50 > sma_200:
            result["trend_direction"] = "Uptrend"
            result["trend_strength"] = "Moderate"
        elif sma_50 < sma_200 and current < sma_50:
            result["trend_direction"] = "Strong Downtrend"
            result["trend_strength"] = "Strong"
        elif sma_50 < sma_200:
            result["trend_direction"] = "Downtrend"
            result["trend_strength"] = "Moderate"
        else:
            result["trend_direction"] = "Sideways"
            result["trend_strength"] = "Weak"
    else:
        # Simpler check with shorter MAs
        sma_20 = closes.rolling(20).mean().iloc[-1]
        sma_50 = closes.rolling(50).mean().iloc[-1] if len(closes) >= 50 else None

        if sma_50 and sma_20 > sma_50:
            result["trend_direction"] = "Uptrend"
            result["trend_strength"] = "Moderate"
        elif sma_50 and sma_20 < sma_50:
            result["trend_direction"] = "Downtrend"
            result["trend_strength"] = "Moderate"
        else:
            result["trend_direction"] = "Sideways"
            result["trend_strength"] = "Weak"

    # --- Average correction cycle ---
    if significant_drawdowns:
        avg_months_between = round((n_days / len(significant_drawdowns)) / 21, 1)
        result["avg_correction_cycle_months"] = avg_months_between

    return result
