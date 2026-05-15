"""
Brain orchestrator — coordinates all brain nodes for a single news article.

Pipeline (per article):
  1. Skip if article already processed
  2. ripple_expand: 1 LLM call → 3-tier RippleGraph
  3. universe_validate: filter to callable assets
  4. per_asset_validate: get snapshot for each candidate
  5. classify_conflict: assign Confirmed/News-only/Conflicted
  6. memory_check: skip if under cooldown
  7. reverse_check: emit REVERSE if new tier-1 contradicts open thesis
  8. emit_call: insert into brain_calls
  9. mark article processed (in same transaction as the calls)
"""
import json
import time
from datetime import datetime
from uuid import uuid4

from sqlalchemy.orm import Session

from src.brain import (
    call_emitter, conflict_classifier, memory, per_asset_validator,
    reverse_trigger, ripple_expander, universe,
)
from src.brain.rate_limiter import BrainRateLimitedError
from src.brain.schemas import (
    Article, Call, NewsSource, PerAssetSnapshot, RippleNode,
)
from src.data.database import BrainRunLog, ProcessedArticle
from src.ai.llm_call_context import set_pipeline_timestamp


def _market_state() -> str:
    """Naive market-hours check (Indian markets 09:15-15:30 IST = 03:45-10:00 UTC)."""
    h = datetime.utcnow().hour
    if 4 <= h < 10:
        return "open"
    if h < 4:
        return "pre-open"
    if h < 12:
        return "post-close"
    return "closed"


def _log(db: Session, run_id: str, article_id: str, node: str, action: str,
         reason: str = "", latency_ms: int = 0) -> None:
    db.add(BrainRunLog(
        run_id=run_id, article_id=article_id, node_name=node,
        action=action, reason=reason, latency_ms=latency_ms,
    ))


def _node_to_call(
    node: RippleNode,
    snapshot: PerAssetSnapshot,
    article: Article,
    bucket: str,
    chain: list[str],
    thesis_id: str,
    direction_override: str | None = None,
) -> Call:
    """Build a Call from a validated ripple node + per-asset snapshot.

    Entry / stop / target are taken from the existing decision_agent's
    pre-computed levels (carried in PerAssetSnapshot.recommended_*).
    """
    direction = direction_override or node.direction

    entry = snapshot.recommended_entry or (
        f"around {snapshot.current_price}" if snapshot.current_price else "market"
    )

    return Call(
        ticker=node.asset_hint,
        direction=direction,
        entry_price=entry,
        entry_window="next 2 hours",
        stop_loss=snapshot.recommended_stop,
        target_price=snapshot.recommended_target,
        time_horizon_days=5 if node.tier == 1 else 7 if node.tier == 2 else 10,
        reasoning=node.reasoning,
        tier_depth=node.tier,
        tier_conflict=bucket,
        conviction=node.conviction,
        ripple_chain=chain,
        source_news=[NewsSource(
            title=article.title, url=article.url, source=article.source,
        )],
        per_asset_snapshot=snapshot,
        thesis_id=thesis_id,
        emit_market_state=_market_state(),
        data_freshness="fresh",
    )


def _build_chain(node: RippleNode, graph_event: str,
                 t1_nodes: list[RippleNode], t2_nodes: list[RippleNode]) -> list[str]:
    """Construct the human-readable ripple chain for the given node."""
    if node.tier == 1:
        return [graph_event, f"T1: {node.asset_hint} {node.direction} ({node.reasoning})"]
    if node.tier == 2:
        parent = t1_nodes[node.parent_idx] if node.parent_idx is not None and node.parent_idx < len(t1_nodes) else None
        chain = [graph_event]
        if parent:
            chain.append(f"T1: {parent.asset_hint} {parent.direction} ({parent.reasoning})")
        chain.append(f"T2: {node.asset_hint} {node.direction} ({node.reasoning})")
        return chain
    if node.tier == 3:
        parent_t2 = t2_nodes[node.parent_idx] if node.parent_idx is not None and node.parent_idx < len(t2_nodes) else None
        grandparent_t1 = None
        if parent_t2 and parent_t2.parent_idx is not None and parent_t2.parent_idx < len(t1_nodes):
            grandparent_t1 = t1_nodes[parent_t2.parent_idx]
        chain = [graph_event]
        if grandparent_t1:
            chain.append(f"T1: {grandparent_t1.asset_hint} {grandparent_t1.direction}")
        if parent_t2:
            chain.append(f"T2: {parent_t2.asset_hint} {parent_t2.direction}")
        chain.append(f"T3: {node.asset_hint} {node.direction} ({node.reasoning})")
        return chain
    return [graph_event]


def run_brain_for_article(article: Article, db: Session) -> list[str]:
    """
    Run the full brain pipeline for one article. Returns list of emitted call_ids.

    Atomicity: marking the article as processed is the LAST commit. If anything
    fails earlier the article stays unprocessed and will be retried.
    """
    run_id = uuid4().hex

    # Step 0: dedup gate
    if db.query(ProcessedArticle).filter_by(article_id=article.article_id).first():
        return []

    set_pipeline_timestamp(datetime.utcnow())

    # Step 1: ripple expand
    t0 = time.monotonic()
    try:
        graph = ripple_expander.expand_ripples(article)
    except BrainRateLimitedError as e:
        # Persistent LLM rate-limit — log and propagate so news_poll_job's
        # circuit-breaker can trip instead of grinding through every article.
        _log(db, run_id, article.article_id, "ripple_expand", "error", str(e))
        db.commit()
        raise
    except Exception as e:
        _log(db, run_id, article.article_id, "ripple_expand", "error", str(e))
        db.commit()
        return []
    _log(db, run_id, article.article_id, "ripple_expand", "ok",
         f"t1={len(graph.tier_1)} t2={len(graph.tier_2)} t3={len(graph.tier_3)}",
         int((time.monotonic() - t0) * 1000))

    all_nodes = graph.tier_1 + graph.tier_2 + graph.tier_3
    if not all_nodes:
        # Mark processed even when empty to avoid reprocessing
        db.add(ProcessedArticle(article_id=article.article_id, source=article.source))
        db.commit()
        return []

    # Step 2: universe validation
    validated = universe.validate_assets(all_nodes, db)
    _log(db, run_id, article.article_id, "universe_validate", "ok",
         f"in={len(all_nodes)} out={len(validated)}")

    emitted_call_ids: list[str] = []

    # Step 3-7: per-candidate processing
    for node in validated:
        # Per-asset snapshot
        try:
            snapshot = per_asset_validator.get_snapshot(node.asset_hint, db)
        except Exception as e:
            _log(db, run_id, article.article_id, "per_asset", "error",
                 f"{node.asset_hint}: {e}")
            continue

        # Conflict classification
        bucket = conflict_classifier.classify(node, snapshot)

        # Reverse trigger (only fires for tier 1 with conviction >= threshold)
        reverse_info = reverse_trigger.check_for_reverse(node, article, db)
        if reverse_info and reverse_info["should_reverse"]:
            # Emit REVERSE call and close the original thesis
            new_thesis_id = memory.open_thesis(
                asset=node.asset_hint, direction=node.direction,
                time_horizon_days=5, conviction=node.conviction,
                source_news_ids=[article.article_id], db=db,
            )
            chain = _build_chain(node, graph.event, graph.tier_1, graph.tier_2)
            chain.insert(0, f"REVERSE of thesis {reverse_info['original_thesis_id']}")
            call = _node_to_call(node, snapshot, article, bucket, chain,
                                 thesis_id=new_thesis_id, direction_override="REVERSE")
            cid = call_emitter.emit_call(call, article_id=article.article_id, db=db)
            memory.close_thesis(reverse_info["original_thesis_id"], "reversed", cid, db)
            emitted_call_ids.append(cid)
            continue

        # Cooldown check
        if memory.is_under_cooldown(node.asset_hint, node.direction, db):
            _log(db, run_id, article.article_id, "memory_check", "skip-cooldown",
                 f"{node.asset_hint}/{node.direction}")
            continue

        # Open new thesis + emit call
        time_horizon = 5 if node.tier == 1 else 7 if node.tier == 2 else 10
        thesis_id = memory.open_thesis(
            asset=node.asset_hint, direction=node.direction,
            time_horizon_days=time_horizon, conviction=node.conviction,
            source_news_ids=[article.article_id], db=db,
        )
        chain = _build_chain(node, graph.event, graph.tier_1, graph.tier_2)
        call = _node_to_call(node, snapshot, article, bucket, chain, thesis_id)
        cid = call_emitter.emit_call(call, article_id=article.article_id, db=db)
        emitted_call_ids.append(cid)

    # Step 8: mark article processed (last commit; provides idempotency)
    db.add(ProcessedArticle(article_id=article.article_id, source=article.source))
    db.commit()

    _log(db, run_id, article.article_id, "emit_calls", "ok",
         f"emitted={len(emitted_call_ids)}")
    db.commit()

    return emitted_call_ids


def run_brain_batch(articles: list[Article], db: Session) -> dict[str, list[str]]:
    """Convenience wrapper to process a batch of articles."""
    out: dict[str, list[str]] = {}
    for article in articles:
        out[article.article_id] = run_brain_for_article(article, db)
    return out
