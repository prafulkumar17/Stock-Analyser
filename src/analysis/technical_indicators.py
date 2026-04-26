"""
Technical Indicators — computes RSI, MACD, SMA, Bollinger Bands, ATR, volume trend.
Uses pandas-ta for reliable calculations.
"""
import pandas as pd

try:
    import pandas_ta as ta

    HAS_PANDAS_TA = True
except ImportError:
    HAS_PANDAS_TA = False

import numpy as np


def compute_technical_indicators(df: pd.DataFrame) -> dict:
    """
    Compute a comprehensive set of technical indicators from OHLCV data.

    Args:
        df: DataFrame with columns: date, open, high, low, close, volume

    Returns:
        dict of computed indicators
    """
    if df.empty or len(df) < 50:
        return {"error": "Insufficient data for technical analysis"}

    closes = df["close"]
    highs = df["high"]
    lows = df["low"]
    volumes = df["volume"]

    indicators = {}

    if HAS_PANDAS_TA:
        # --- pandas-ta powered calculations ---
        # RSI (14-period)
        rsi = ta.rsi(closes, length=14)
        indicators["rsi"] = round(rsi.iloc[-1], 2) if rsi is not None and not rsi.empty else None

        # MACD (12, 26, 9)
        macd_result = ta.macd(closes, fast=12, slow=26, signal=9)
        if macd_result is not None and not macd_result.empty:
            macd_line = macd_result.iloc[-1, 0]
            signal_line = macd_result.iloc[-1, 2] if macd_result.shape[1] > 2 else None
            histogram = macd_result.iloc[-1, 1] if macd_result.shape[1] > 1 else None
            indicators["macd_line"] = round(macd_line, 2) if not pd.isna(macd_line) else None
            indicators["macd_signal"] = round(signal_line, 2) if signal_line and not pd.isna(signal_line) else None
            indicators["macd_histogram"] = round(histogram, 2) if histogram and not pd.isna(histogram) else None

            # Determine crossover
            if indicators["macd_line"] is not None and indicators["macd_signal"] is not None:
                if indicators["macd_line"] > indicators["macd_signal"]:
                    indicators["macd_crossover"] = "Bullish crossover"
                else:
                    indicators["macd_crossover"] = "Bearish crossover"

        # SMAs
        sma_50 = ta.sma(closes, length=50)
        sma_200 = ta.sma(closes, length=200) if len(closes) >= 200 else None
        indicators["sma_50"] = round(sma_50.iloc[-1], 2) if sma_50 is not None and not sma_50.empty else None
        indicators["sma_200"] = round(sma_200.iloc[-1], 2) if sma_200 is not None and not sma_200.empty else None

        # Bollinger Bands (20-period, 2 std)
        bbands = ta.bbands(closes, length=20, std=2)
        if bbands is not None and not bbands.empty:
            indicators["bollinger_upper"] = round(bbands.iloc[-1, 0], 2) if not pd.isna(bbands.iloc[-1, 0]) else None
            indicators["bollinger_lower"] = round(bbands.iloc[-1, 2], 2) if bbands.shape[1] > 2 and not pd.isna(bbands.iloc[-1, 2]) else None

        # ATR (14-period)
        atr = ta.atr(highs, lows, closes, length=14)
        indicators["atr"] = round(atr.iloc[-1], 2) if atr is not None and not atr.empty else None

    else:
        # --- Fallback: manual calculations (no pandas-ta) ---
        # RSI
        delta = closes.diff()
        gain = (delta.where(delta > 0, 0)).rolling(window=14).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(window=14).mean()
        rs = gain / loss
        rs.replace([np.inf, -np.inf], np.nan, inplace=True)
        rsi = 100 - (100 / (1 + rs))
        indicators["rsi"] = round(rsi.iloc[-1], 2) if not pd.isna(rsi.iloc[-1]) else None

        # MACD
        exp12 = closes.ewm(span=12, adjust=False).mean()
        exp26 = closes.ewm(span=26, adjust=False).mean()
        macd_line = exp12 - exp26
        signal_line = macd_line.ewm(span=9, adjust=False).mean()
        histogram = macd_line - signal_line
        indicators["macd_line"] = round(macd_line.iloc[-1], 2)
        indicators["macd_signal"] = round(signal_line.iloc[-1], 2)
        indicators["macd_histogram"] = round(histogram.iloc[-1], 2)
        if macd_line.iloc[-1] > signal_line.iloc[-1]:
            indicators["macd_crossover"] = "Bullish crossover"
        else:
            indicators["macd_crossover"] = "Bearish crossover"

        # SMAs
        sma_50 = closes.rolling(window=50).mean()
        indicators["sma_50"] = round(sma_50.iloc[-1], 2) if not pd.isna(sma_50.iloc[-1]) else None
        if len(closes) >= 200:
            sma_200 = closes.rolling(window=200).mean()
            indicators["sma_200"] = round(sma_200.iloc[-1], 2) if not pd.isna(sma_200.iloc[-1]) else None

        # Bollinger Bands
        bb_sma = closes.rolling(window=20).mean()
        bb_std = closes.rolling(window=20).std()
        indicators["bollinger_upper"] = round((bb_sma + 2 * bb_std).iloc[-1], 2)
        indicators["bollinger_lower"] = round((bb_sma - 2 * bb_std).iloc[-1], 2)

        # ATR
        tr = pd.DataFrame({
            "hl": highs - lows,
            "hc": (highs - closes.shift()).abs(),
            "lc": (lows - closes.shift()).abs(),
        }).max(axis=1)
        atr = tr.rolling(window=14).mean()
        indicators["atr"] = round(atr.iloc[-1], 2) if not pd.isna(atr.iloc[-1]) else None

    # --- Common calculations ---
    # Volume trend (compare recent 20-day avg vs 50-day avg)
    vol_20 = volumes.tail(20).mean()
    vol_50 = volumes.tail(50).mean()
    if vol_50 > 0:
        vol_ratio = vol_20 / vol_50
        if vol_ratio > 1.2:
            indicators["volume_trend"] = "Increasing"
        elif vol_ratio < 0.8:
            indicators["volume_trend"] = "Decreasing"
        else:
            indicators["volume_trend"] = "Stable"

    # Support and Resistance (simple recent min/max 20 days)
    recent = df.tail(20)
    indicators["support"] = round(recent["low"].min(), 2)
    indicators["resistance"] = round(recent["high"].max(), 2)

    # Current price
    indicators["current_price"] = round(closes.iloc[-1], 2)

    return indicators
