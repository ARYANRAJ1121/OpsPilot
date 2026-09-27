"""Knowledge Retrieval Agent — local hybrid RAG with inspectable evidence."""

from __future__ import annotations

from opspilot.rag import extract_metadata, get_retriever
from opspilot.schemas import (
    IngestionOutput,
    KnowledgeRetrievalOutput,
    RetrievalMetadata,
    RouterOutput,
    ToolOutput,
)


def run_knowledge_retrieval(
    ingestion: IngestionOutput,
    router: RouterOutput,
) -> KnowledgeRetrievalOutput:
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
