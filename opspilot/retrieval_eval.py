"""Offline retrieval and grounded-diagnosis evaluation utilities."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from opspilot.rag import get_retriever


def retrieval_metrics(cases: list[dict[str, Any]], *, top_k: int = 5) -> dict[str, float]:
    """Calculate Recall@K, Precision@K, MRR, and NDCG from labelled cases."""
    retriever = get_retriever()
    recall = precision = reciprocal_rank = ndcg = 0.0
    for case in cases:
        results, _ = retriever.search(case["incident"], top_k=top_k)
        ids = [result.chunk.document_id for result in results]
        relevant = set(case["relevant_documents"])
        hits = [index for index, doc_id in enumerate(ids, 1) if doc_id in relevant]
        recall += bool(hits)
        precision += len(hits) / top_k
        reciprocal_rank += 1 / hits[0] if hits else 0.0
        dcg = sum(1 / math.log2(rank + 1) for rank in hits)
        ideal = sum(1 / math.log2(rank + 1) for rank in range(1, min(len(relevant), top_k) + 1))
        ndcg += dcg / ideal if ideal else 0.0
    count = max(len(cases), 1)
    return {
        f"recall_at_{top_k}": round(recall / count, 4),
        f"precision_at_{top_k}": round(precision / count, 4),
        "mrr": round(reciprocal_rank / count, 4),
        "ndcg": round(ndcg / count, 4),
        "cases": len(cases),
    }


def load_retrieval_cases(
    path: Path = Path("data/eval/retrieval_cases.json"),
) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))
    return cases


def evaluate_retrieval(path: Path = Path("data/eval/retrieval_cases.json")) -> dict[str, float]:
    return retrieval_metrics(load_retrieval_cases(path))


def diagnosis_metrics(state: dict[str, Any], *, expected_root_cause: str) -> dict[str, float]:
    """Deterministic groundedness proxy suitable for CI, not an LLM judge."""
    diagnosis = state.get("diagnosis")
    if diagnosis is None:
        return {"groundedness": 0.0, "evidence_coverage": 0.0, "correctness": 0.0}
    evidence_ids = {item.evidence_id for item in diagnosis.evidence if item.evidence_id}
    linked = [hypothesis for hypothesis in diagnosis.hypotheses if hypothesis.supporting_evidence]
    grounded = all(set(hypothesis.supporting_evidence) <= evidence_ids for hypothesis in linked)
    terms = set(expected_root_cause.lower().split())
    correctness = len(terms & set(diagnosis.diagnosis.lower().split())) / max(len(terms), 1)
    return {
        "groundedness": float(grounded),
        "evidence_coverage": round(len(linked) / max(len(diagnosis.hypotheses), 1), 4),
        "correctness": round(correctness, 4),
    }
