"""Knowledge Retrieval Agent — local hybrid RAG with inspectable evidence.

When ``OPSPILOT_RETRIEVAL_CRITIC_ENABLED=true`` (default), the agent runs the
full hybrid retriever with multi-query rewriting, BM25+vector fusion, and
reranking.  When ``false``, it falls back to the original single
``search_runbook`` tool call — the pre-critic baseline used for A/B eval diffs.
"""

from __future__ import annotations

from typing import Any

import structlog

from opspilot.config import get_settings
from opspilot.schemas import (
    IngestionOutput,
    KnowledgeRetrievalOutput,
    RetrievalMetadata,
    RouterOutput,
    ToolOutput,
)

log = structlog.get_logger(__name__)


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def run_knowledge_retrieval(
    ingestion: IngestionOutput,
    router: RouterOutput,
) -> KnowledgeRetrievalOutput:
    settings = get_settings()
    if settings.retrieval_critic_enabled:
        return _critic_path(ingestion, router)
    return _baseline_path(ingestion, router)


# ---------------------------------------------------------------------------
# Critic path — hybrid RAG (default)
# ---------------------------------------------------------------------------


def _critic_path(
    ingestion: IngestionOutput,
    router: RouterOutput,
) -> KnowledgeRetrievalOutput:
    from opspilot.rag import extract_metadata, get_retriever

    query = f"{ingestion.normalized_title} {ingestion.normalized_body}"
    metadata = extract_metadata(query)
    retriever = get_retriever()
    articles, diagnostics = retriever.search(query, metadata=metadata)
    results = [article.as_dict() for article in articles]
    retrieved = ToolOutput(
        tool_name="hybrid_retrieval",
        parameters={"query": query, "filters": metadata},
        result={"results": results, **diagnostics},
    )
    titles = ", ".join(article["title"] for article in results) or "none"

    return KnowledgeRetrievalOutput(
        event_id=ingestion.event_id,
        tool_outputs=[retrieved],
        articles_summary=f"Hybrid RAG retrieved {len(results)} evidence chunk(s): {titles}",
        retrieval_metadata=RetrievalMetadata(
            relevance_score=round(results[0]["score"], 4) if results else 0.0,
            iterations=len(diagnostics["queries"]),
            query_original=query,
            query_refined=diagnostics["queries"][1] if len(diagnostics["queries"]) > 1 else None,
            reranked=True,
        ),
    )


# ---------------------------------------------------------------------------
# Baseline path — single search_runbook call (critic OFF)
# ---------------------------------------------------------------------------


def _baseline_path(
    ingestion: IngestionOutput,
    router: RouterOutput,
) -> KnowledgeRetrievalOutput:
    from opspilot.tools.simulated import execute_tool

    query = f"{router.incident_type} {ingestion.normalized_title}"
    runbook = execute_tool("search_runbook", {"query": query})
    articles = runbook.result.get("results", [])
    titles = ", ".join(a.get("title", "untitled") for a in articles) or "none"

    # Compute a simple keyword-overlap relevance score for the baseline
    relevance = _keyword_relevance(query, articles)

    return KnowledgeRetrievalOutput(
        event_id=ingestion.event_id,
        tool_outputs=[runbook],
        articles_summary=f"Retrieved {len(articles)} runbook(s): {titles}",
        retrieval_metadata=RetrievalMetadata(
            relevance_score=round(relevance, 4),
            iterations=1,
            query_original=query,
            query_refined=None,
            reranked=False,
        ),
    )


def _keyword_relevance(query: str, articles: list[dict[str, Any]]) -> float:
    """Deterministic keyword-overlap relevance scorer for baseline path."""
    if not articles:
        return 0.0
    query_tokens = set(query.lower().split())
    if not query_tokens:
        return 0.0
    best = 0.0
    for article in articles:
        text = f"{article.get('title', '')} {' '.join(article.get('steps', []))}".lower()
        doc_tokens = set(text.split())
        overlap = len(query_tokens & doc_tokens) / len(query_tokens)
        best = max(best, overlap)
    return best
