from __future__ import annotations

from opspilot.rag import HybridRetriever, extract_metadata, rewrite_queries
from opspilot.retrieval_eval import evaluate_retrieval


def test_rewrites_informal_deployment_alert() -> None:
    queries = rewrite_queries("checkout is fucked after deployment")
    assert "checkout deployment failure" in queries
    assert any("rollback checkout" in query for query in queries)


def test_metadata_extracts_production_severity_and_service() -> None:
    metadata = extract_metadata("SEV-1 production checkout-api 5xx")
    assert metadata == {
        "service": "checkout-api",
        "environment": "production",
        "severity": "sev-1",
    }


def test_hybrid_retrieval_returns_citable_corpus_evidence() -> None:
    results, diagnostics = HybridRetriever().search(
        "checkout is fucked after deployment with 5xx", top_k=3
    )
    assert results
    assert any(item.chunk.document_id == "postmortem:INC-001" for item in results)
    assert diagnostics["queries"]
    assert diagnostics["embedding_backend"] in {"hashing", "sentence-transformers"}


def test_retrieval_eval_metrics_are_bounded() -> None:
    report = evaluate_retrieval()
    assert report["cases"] >= 15
    assert report["recall_at_5"] >= 0.8
    assert 0 <= report["mrr"] <= 1


def test_eval_fixtures_are_not_indexed() -> None:
    from opspilot.config import get_settings
    from opspilot.rag import load_corpus

    ids = {chunk.document_id for chunk in load_corpus(get_settings().rag_data_dir)}
    assert not any("retrieval_cases" in i or "incident_benchmark" in i for i in ids)
    assert "runbook:memory_leak_oom" in ids
