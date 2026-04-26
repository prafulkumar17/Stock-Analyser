"""
Brain CLI — feed one article (from JSON file) into the brain and print results.

Usage:
    python -m src.brain.cli --article-fixture tests/llm_regression/fixtures/articles/hormuz.json
"""
import argparse
import json
import sys
from pathlib import Path

from src.brain.orchestrator import run_brain_for_article
from src.brain.schemas import Article
from src.data.database import SessionLocal, init_db, BrainCall


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--article-fixture", required=True,
                        help="Path to a JSON file with {article: {...}}")
    args = parser.parse_args()

    init_db()
    fixture = json.loads(Path(args.article_fixture).read_text())
    article = Article(**fixture["article"])

    db = SessionLocal()
    try:
        ids = run_brain_for_article(article, db=db)
        print(f"\nEmitted {len(ids)} call(s):")
        for cid in ids:
            row = db.query(BrainCall).filter_by(call_id=cid).one()
            print(f"  {row.tier_depth}/{row.tier_conflict}  {row.direction:7} "
                  f"{row.ticker:18}  conv={row.conviction:.2f}")
            print(f"      reasoning: {row.reasoning}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
