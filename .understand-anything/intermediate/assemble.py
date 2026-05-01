import json, sys, datetime

root = sys.argv[1]
inter = root + r"\.understand-anything\intermediate"

graph = json.loads(open(inter + r"\assembled-graph.json", encoding="utf-8").read())
layers = json.loads(open(inter + r"\layers.json", encoding="utf-8").read())
tour = json.loads(open(inter + r"\tour.json", encoding="utf-8").read())

full = {
    "version": "1.0.0",
    "project": {
        "name": "Stock-Analyser",
        "languages": ["python", "markdown", "json", "config"],
        "frameworks": ["FastAPI", "LangGraph", "LangChain", "Google Gemini", "APScheduler", "SQLAlchemy", "ChromaDB", "yfinance", "Pydantic"],
        "description": "Stock Research AI: FastAPI-based multi-agent platform delivering institutional-grade equity research (BUY/HOLD/SELL) for Indian NSE/BSE stocks and commodities, powered by LangGraph and Google Gemini.",
        "analyzedAt": datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
        "gitCommitHash": "d7fb2d80cd527bbf2434bd9871b8be70803c388d"
    },
    "nodes": graph["nodes"],
    "edges": graph["edges"],
    "layers": layers,
    "tour": tour
}

out = inter + r"\assembled-graph.json"
open(out, "w", encoding="utf-8").write(json.dumps(full, ensure_ascii=False, indent=2))
print(f"Assembled: {len(full['nodes'])} nodes, {len(full['edges'])} edges, {len(full['layers'])} layers, {len(full['tour'])} tour steps")
