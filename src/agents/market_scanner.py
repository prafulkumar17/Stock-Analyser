"""
Market Scanner — scans a stock universe and ranks by opportunity score.
Updated to use the new orchestrator instead of the old StockResearchAgent.
"""
import time
from src.agents.orchestrator import run_analysis
from src.data.database import SessionLocal, ScanResult


class MarketScanner:
    """
    Scans a stock universe using the full analysis pipeline
    and ranks stocks by opportunity score.
    """

    def __init__(self, stock_universe: list):
        self.universe = stock_universe

    def run_scan(self) -> list:
        """
        Iterate over the universe, analyze each stock, store in DB, and rank.

        Returns:
            list of result dicts sorted by final score
        """
        results = []
        for ticker in self.universe:
            print(f"\nScanning {ticker}...")
            try:
                report = run_analysis(ticker)

                if "error" in report:
                    print(f"  Error: {report['error']}")
                    continue

                tech = report.get("technical", {})
                fund = report.get("fundamental", {})
                news = report.get("news", {})
                rec = report.get("recommendation", {})

                res = {
                    "ticker": ticker,
                    "technical_score": tech.get("score", 0),
                    "fundamental_score": fund.get("score", 0),
                    "news_sentiment_score": news.get("score", 0),
                    "final_score": rec.get("final_score", 0),
                    "trend": tech.get("trend", "Unknown"),
                    "recommendation": rec.get("decision", "HOLD"),
                    "confidence": rec.get("confidence", 0),
                    "reasoning": rec.get("reasoning", ""),
                }

                results.append(res)
                self._save_to_db(res)

                time.sleep(1)  # Rate limit
            except Exception as e:
                print(f"  Error scanning {ticker}: {e}")

        self._generate_report(results)
        return results

    def _save_to_db(self, res: dict):
        """Save scan result to database."""
        db = SessionLocal()
        try:
            scan_record = ScanResult(
                ticker=res["ticker"],
                technical_score=res["technical_score"],
                fundamental_score=res["fundamental_score"],
                news_sentiment_score=res["news_sentiment_score"],
                final_opportunity_score=res["final_score"],
                trend=res["trend"],
                recommendation=res["recommendation"],
            )
            db.add(scan_record)
            db.commit()
            print(f"  Saved {res['ticker']} to database.")
        except Exception as e:
            db.rollback()
            print(f"  DB save failed: {e}")
        finally:
            db.close()

    def _generate_report(self, results: list):
        """Print a formatted scanner report."""
        if not results:
            print("\nNo results to report.")
            return

        sorted_res = sorted(results, key=lambda x: x["final_score"], reverse=True)

        print(f"\n{'='*60}")
        print("  MARKET SCANNER RESULTS")
        print(f"{'='*60}")

        print("\n## Top Buy Candidates (Score >= 7)")
        for r in sorted_res:
            if r["recommendation"] == "BUY" and r["final_score"] >= 7:
                print(f"  ★ {r['ticker']} | Score: {r['final_score']} | "
                      f"Trend: {r['trend']} | Confidence: {r['confidence']}%")

        print("\n## Watchlist (Score 5-7)")
        for r in sorted_res:
            if r["recommendation"] in ("BUY", "HOLD") and 5 <= r["final_score"] < 7:
                print(f"  ◆ {r['ticker']} | Score: {r['final_score']} | "
                      f"Trend: {r['trend']}")

        print("\n## Risk / Bearish (Score < 4)")
        for r in sorted_res:
            if r["recommendation"] == "SELL" or r["final_score"] < 4:
                print(f"  ▼ {r['ticker']} | Score: {r['final_score']} | "
                      f"Trend: {r['trend']}")

        print(f"\n{'='*60}\n")


if __name__ == "__main__":
    universe = ["RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "INFY.NS", "ITC.NS"]
    scanner = MarketScanner(universe)
    scanner.run_scan()
