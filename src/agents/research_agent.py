"""
Research Agent — runs after the Decision Agent for BUY/SELL recommendations.
Fetches deeper market context from Moneycontrol (news + price) and uses
the LLM to synthesize a research brief with key developments and risks.
"""
from src.services.moneycontrol_service import (
    get_mc_news_for_ticker,
    get_mc_price,
    get_mc_all_news,
    search_mc_news,
)
from src.ai.llm_provider import get_llm
from src.ai.llm_call_context import LLMCallContext, get_pipeline_timestamp, set_llm_context
from langchain_core.messages import HumanMessage, SystemMessage


RESEARCH_SYSTEM_PROMPT = """You are a senior equity/commodity research analyst.
You have been given a BUY or SELL recommendation for a stock or commodity.
Using the Moneycontrol news articles and price data provided, produce a
concise research brief. Your brief must include:

1. KEY DEVELOPMENTS: 3-5 bullet points of recent news events that impact this asset
2. RISKS: 2-3 key risks an investor should be aware of
3. RESEARCH SUMMARY: A 3-4 sentence synthesis of all information

Be specific, cite article titles when relevant, and ground your analysis in facts.

Return your response in this exact format:
KEY_DEVELOPMENTS:
- [bullet 1]
- [bullet 2]
- [bullet 3]
RISKS:
- [risk 1]
- [risk 2]
RESEARCH_SUMMARY: [your 3-4 sentence summary]"""


def run_research(ticker: str, decision: str, reasoning: str = "") -> dict:
    """
    Execute post-decision research for a stock or commodity.

    Fetches Moneycontrol data and produces an LLM-powered research brief.

    Args:
        ticker: Stock ticker (e.g., 'TCS.NS') or commodity name
        decision: The recommendation (BUY/SELL)
        reasoning: The decision agent's reasoning for context

    Returns:
        dict with: moneycontrol_news, mc_price_data, key_developments,
                   risks, research_summary
    """
    # Step 1: Fetch Moneycontrol news for the ticker
    mc_news = get_mc_news_for_ticker(ticker)

    # Step 2: Also search broader Moneycontrol news by keyword
    clean_name = ticker.replace(".NS", "").replace(".BO", "")
    broader_news = search_mc_news(clean_name)

    # Merge and deduplicate by title
    seen_titles = {a["title"] for a in mc_news if a.get("title")}
    for article in broader_news:
        if article.get("title") and article["title"] not in seen_titles:
            mc_news.append({
                "title": article.get("title", ""),
                "summary": "",
                "source": "Moneycontrol",
                "url": article.get("link", ""),
                "publication_date": article.get("date", ""),
            })
            seen_titles.add(article["title"])

    # Step 3: Fetch Moneycontrol price data
    mc_price = get_mc_price(ticker)

    # Step 4: LLM-powered research synthesis
    llm_result = _llm_research(ticker, decision, reasoning, mc_news, mc_price)

    return {
        "moneycontrol_news": mc_news[:10],  # Limit to 10 articles
        "mc_price_data": mc_price if "error" not in mc_price else None,
        "key_developments": llm_result.get("key_developments", []),
        "risks": llm_result.get("risks", []),
        "research_summary": llm_result.get("research_summary", ""),
    }


def run_commodity_research(commodity: str) -> dict:
    """
    Research a commodity by searching Moneycontrol news.
    Commodities don't have exchange tickers, so we search by name.

    Args:
        commodity: Commodity name (e.g., 'Gold', 'Crude Oil', 'Silver')

    Returns:
        dict with news articles and LLM research summary
    """
    # Search Moneycontrol news for the commodity
    mc_news = search_mc_news(commodity)

    # Also try with related terms
    commodity_aliases = _get_commodity_aliases(commodity)
    for alias in commodity_aliases:
        additional = search_mc_news(alias)
        seen = {a.get("title", "") for a in mc_news}
        for article in additional:
            if article.get("title") and article["title"] not in seen:
                mc_news.append(article)
                seen.add(article["title"])

    # Convert to standard article format
    normalized = []
    for a in mc_news:
        normalized.append({
            "title": a.get("title", ""),
            "summary": "",
            "source": "Moneycontrol",
            "url": a.get("link", ""),
            "publication_date": a.get("date", ""),
        })

    # LLM summary
    llm_result = _llm_research(
        commodity, "RESEARCH", "", normalized, {}
    )

    return {
        "commodity": commodity,
        "moneycontrol_news": normalized[:10],
        "key_developments": llm_result.get("key_developments", []),
        "risks": llm_result.get("risks", []),
        "research_summary": llm_result.get("research_summary", ""),
    }


def _get_commodity_aliases(commodity: str) -> list:
    """Return common search aliases for commodities."""
    aliases = {
        "gold": ["gold price", "gold rate", "MCX gold"],
        "silver": ["silver price", "silver rate", "MCX silver"],
        "crude oil": ["crude oil price", "brent crude", "WTI crude"],
        "natural gas": ["natural gas price", "MCX natural gas"],
        "copper": ["copper price", "MCX copper"],
        "aluminium": ["aluminium price"],
        "zinc": ["zinc price"],
        "cotton": ["cotton price", "MCX cotton"],
    }
    return aliases.get(commodity.lower(), [])


def _llm_research(
    ticker: str,
    decision: str,
    reasoning: str,
    news: list,
    price_data: dict,
) -> dict:
    """Use LLM to synthesize a research brief from Moneycontrol data."""
    try:
        llm = get_llm()

        # Format news for the prompt
        news_text = ""
        for i, a in enumerate(news[:10], 1):
            news_text += f"\n{i}. {a.get('title', 'No title')}"
            if a.get("publication_date"):
                news_text += f" ({a['publication_date']})"

        if not news_text:
            news_text = "\nNo recent Moneycontrol news available."

        # Format price data
        price_text = ""
        if price_data and "error" not in price_data:
            price_text = f"\nMoneycontrol Price Data: {price_data}"

        prompt = f"""Research brief for {ticker} (Recommendation: {decision})

Decision reasoning: {reasoning or 'Not provided'}

Recent Moneycontrol News:{news_text}
{price_text}

Based on this information, produce your research brief."""

        messages = [
            SystemMessage(content=RESEARCH_SYSTEM_PROMPT),
            HumanMessage(content=prompt),
        ]
        set_llm_context(LLMCallContext(
            agent_name="research_agent",
            call_purpose="research synthesis",
            ticker=ticker,
            asset_class="NSE",
            signal_timestamp=get_pipeline_timestamp(),
        ))
        response = llm.invoke(messages)
        return _parse_research_response(response.content)

    except Exception as e:
        return {
            "research_summary": f"Research synthesis unavailable: {e}",
            "key_developments": [],
            "risks": [],
        }


def _parse_research_response(text: str) -> dict:
    """Parse the structured LLM research response."""
    result = {
        "key_developments": [],
        "risks": [],
        "research_summary": "",
    }

    current_section = None
    for line in text.strip().split("\n"):
        line = line.strip()

        if line.startswith("KEY_DEVELOPMENTS:"):
            current_section = "key_developments"
            continue
        elif line.startswith("RISKS:"):
            current_section = "risks"
            continue
        elif line.startswith("RESEARCH_SUMMARY:"):
            result["research_summary"] = line.split(":", 1)[1].strip()
            current_section = "summary_continuation"
            continue

        # Collect bullet points
        if current_section in ("key_developments", "risks") and line.startswith("- "):
            result[current_section].append(line[2:].strip())
        elif current_section == "summary_continuation" and line:
            result["research_summary"] += " " + line

    return result
