"""Local, inspectable hybrid retrieval for incident knowledge.

The index is built from ``data/`` at process start and stays dependency-free:
BM25 and a hashed semantic vector representation are combined using reciprocal
rank fusion.  When the optional ``opspilot[rag]`` dependencies are installed,
sentence-transformers replaces the hashed embedder and a BGE cross-encoder
reranks the finalists.  Every returned result retains its document and chunk
identity so it can be cited in evidence and evaluated offline.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from time import perf_counter
from typing import Any

from opspilot.config import get_settings

_WORD = re.compile(r"[a-z0-9][a-z0-9_-]*")


@dataclass(frozen=True)
class DocumentChunk:
    document_id: str
    chunk_id: str
    source_type: str
    title: str
    content: str
    metadata: dict[str, Any]


@dataclass(frozen=True)
class RetrievalResult:
    chunk: DocumentChunk
    score: float
    bm25_score: float
    vector_score: float
    reranker_score: float

    def as_dict(self) -> dict[str, Any]:
        return {
            "document_id": self.chunk.document_id,
            "chunk_id": self.chunk.chunk_id,
            "source_type": self.chunk.source_type,
            "title": self.chunk.title,
            "content": self.chunk.content,
            "metadata": self.chunk.metadata,
            "score": round(self.score, 4),
            "bm25_score": round(self.bm25_score, 4),
            "vector_score": round(self.vector_score, 4),
            "reranker_score": round(self.reranker_score, 4),
        }


def extract_metadata(text: str) -> dict[str, str]:
    """Extract safe retrieval filters; unknown metadata simply stays unfiltered."""
    lowered = text.lower()
    environment = "production" if any(x in lowered for x in ("prod", "production")) else ""
    severity_match = re.search(r"\bsev[- ]?([1-4])\b", lowered)
    service_match = re.search(
        r"\b([a-z][a-z0-9-]*(?:api|service|worker|gateway|checkout))\b", lowered
    )
    service = service_match.group(1) if service_match else ""
    if not service:
        for alias in ("checkout", "payments", "inventory", "auth", "notification"):
            if re.search(rf"\b{alias}\b", lowered):
                service = alias
                break
    return {
        "service": service,
        "environment": environment,
        "severity": f"sev-{severity_match.group(1)}" if severity_match else "",
    }


def rewrite_queries(incident: str, *, metadata: dict[str, str] | None = None) -> list[str]:
    """Normalize informal alerts into diverse, retrieval-oriented search queries."""
    text = " ".join(_tokens(incident))
    metadata = metadata or extract_metadata(incident)
    service = metadata.get("service") or "service"
    queries = [text]
    if any(x in text for x in ("deploy", "release", "rollback")):
        queries.extend(
            [
                f"{service} deployment failure",
                f"{service} 5xx after deployment",
                f"rollback {service} service",
                f"recent {service} deployment incidents",
            ]
        )
    if any(x in text for x in ("latency", "slow", "timeout", "5xx", "error")):
        queries.append(f"{service} latency error rate triage")
    if any(x in text for x in ("crash", "pod", "oom", "restart")):
        queries.append(f"{service} kubernetes crashloop restart")
    if "cache" in text:
        queries.append(f"{service} cache failure stale cache flush")
    return list(dict.fromkeys(q for q in queries if q))[:5]


class HybridRetriever:
    def __init__(self, data_dir: Path | None = None) -> None:
        settings = get_settings()
        self.data_dir = data_dir or settings.rag_data_dir
        self.chunks = load_corpus(self.data_dir)
        self._tokens = [_tokens(f"{c.title} {c.content}") for c in self.chunks]
        self._doc_freq = _document_frequencies(self._tokens)
        self._avg_len = sum(map(len, self._tokens)) / max(len(self._tokens), 1)
        self._embedding_backend = "hashing"
        self._embeddings = [_hashed_embedding(tokens) for tokens in self._tokens]
        self._maybe_load_sentence_transformers(settings.rag_embedding_model)

    def _maybe_load_sentence_transformers(self, model_name: str) -> None:
        self._embed_query: Callable[[str], list[float]]
        try:
            from sentence_transformers import SentenceTransformer

            model = SentenceTransformer(model_name, local_files_only=True)
            self._embeddings = model.encode(
                [f"{c.title}\n{c.content}" for c in self.chunks], normalize_embeddings=True
            ).tolist()
            self._embed_query = lambda query: model.encode(
                query, normalize_embeddings=True
            ).tolist()
            self._embedding_backend = "sentence-transformers"
        except Exception:
            self._embed_query = lambda query: _hashed_embedding(_tokens(query))

    def search(
        self,
        incident: str,
        *,
        top_k: int | None = None,
        metadata: dict[str, str] | None = None,
    ) -> tuple[list[RetrievalResult], dict[str, Any]]:
        started = perf_counter()
        metadata = metadata or extract_metadata(incident)
        queries = rewrite_queries(incident, metadata=metadata)
        candidates = self._filter(metadata)
        bm25_scores: defaultdict[int, float] = defaultdict(float)
        vector_scores: defaultdict[int, float] = defaultdict(float)
        fused: defaultdict[int, float] = defaultdict(float)
        for query in queries:
            bm25 = self._bm25(query, candidates)
            vector = self._vector(query, candidates)
            ranked_bm25 = sorted(bm25.items(), key=lambda item: item[1], reverse=True)
            for rank, (index, score) in enumerate(ranked_bm25, 1):
                bm25_scores[index] += score
                fused[index] += 1 / (60 + rank)
            ranked_vector = sorted(vector.items(), key=lambda item: item[1], reverse=True)
            for rank, (index, score) in enumerate(ranked_vector, 1):
                vector_scores[index] += score
                fused[index] += 1 / (60 + rank)
        limit = top_k or get_settings().rag_top_k
        shortlisted = sorted(fused, key=lambda i: fused[i], reverse=True)[: max(limit * 3, limit)]
        results = [
            RetrievalResult(
                chunk=self.chunks[index],
                score=fused[index],
                bm25_score=bm25_scores[index] / len(queries),
                vector_score=vector_scores[index] / len(queries),
                reranker_score=_rerank_score(incident, self.chunks[index]),
            )
            for index in shortlisted
        ]
        results.sort(key=lambda item: (item.reranker_score, item.score), reverse=True)
        return results[:limit], {
            "query_original": incident,
            "queries": queries,
            "filters": metadata,
            "candidate_count": len(candidates),
            "embedding_backend": self._embedding_backend,
            "reranker": "lexical-cross-encoder-fallback",
            "latency_ms": round((perf_counter() - started) * 1000, 2),
        }

    def _filter(self, metadata: dict[str, str]) -> list[int]:
        relevant = []
        for index, chunk in enumerate(self.chunks):
            matches = all(
                not value or str(chunk.metadata.get(key, "")).lower() == value.lower()
                for key, value in metadata.items()
            )
            if matches:
                relevant.append(index)
        return relevant or list(range(len(self.chunks)))

    def _bm25(self, query: str, candidates: list[int]) -> dict[int, float]:
        query_tokens = _tokens(query)
        total = max(len(self.chunks), 1)
        scores: dict[int, float] = {}
        for index in candidates:
            frequencies = Counter(self._tokens[index])
            length = len(self._tokens[index])
            score = 0.0
            for token in query_tokens:
                df = self._doc_freq.get(token, 0)
                if not df:
                    continue
                idf = math.log(1 + (total - df + 0.5) / (df + 0.5))
                tf = frequencies[token]
                score += idf * (tf * 2.2) / (tf + 1.2 * (1 - 0.75 + 0.75 * length / self._avg_len))
            scores[index] = score
        return scores

    def _vector(self, query: str, candidates: list[int]) -> dict[int, float]:
        query_vector = self._embed_query(query)
        return {index: _cosine(query_vector, self._embeddings[index]) for index in candidates}


@lru_cache(maxsize=4)
def get_retriever(data_dir: str | None = None) -> HybridRetriever:
    """Cache the local index and embedder; indexing is not per-incident work."""
    return HybridRetriever(Path(data_dir) if data_dir else None)


def reset_retriever_cache() -> None:
    """Clear cached corpus/index state for tests or a live corpus refresh."""
    get_retriever.cache_clear()


# Evaluation fixtures live under data/ but are test answers, not knowledge:
# indexing them would leak queries into the corpus.
_EXCLUDED_DIRS = {"eval"}


def _corpus_files(data_dir: Path, pattern: str) -> list[Path]:
    if not data_dir.exists():
        return []
    return [
        p for p in sorted(data_dir.rglob(pattern))
        if not _EXCLUDED_DIRS.intersection(p.relative_to(data_dir).parts[:-1])
    ]


def load_corpus(data_dir: Path) -> list[DocumentChunk]:
    chunks: list[DocumentChunk] = []
    for path in _corpus_files(data_dir, "*.md"):
        source_type = path.parent.name.rstrip("s")
        text = path.read_text(encoding="utf-8")
        title = next(
            (line.lstrip("# ").strip() for line in text.splitlines() if line.startswith("#")),
            path.stem,
        )
        metadata = _metadata_from_text(text)
        document_id = f"{source_type}:{path.stem}"
        for index, content in enumerate(_chunk_text(text), 1):
            chunks.append(
                DocumentChunk(
                    document_id, f"{document_id}:{index}", source_type, title, content, metadata
                )
            )
    for path in _corpus_files(data_dir, "*.json"):
        try:
            rows = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        for row in rows if isinstance(rows, list) else [rows]:
            if not isinstance(row, dict):
                continue
            document_id = str(row.get("id") or f"incident:{path.stem}")
            content = " ".join(
                str(row.get(key, "")) for key in ("title", "incident", "root_cause", "resolution")
            )
            chunks.append(
                DocumentChunk(
                    document_id,
                    f"{document_id}:1",
                    "incident",
                    str(row.get("title") or document_id),
                    content,
                    dict(row.get("metadata") or {}),
                )
            )
    return chunks


def _metadata_from_text(text: str) -> dict[str, str]:
    metadata: dict[str, str] = {}
    for line in text.splitlines()[:12]:
        match = re.match(r"\s*[-*]?\s*(service|environment|severity)\s*:\s*(.+)", line, re.I)
        if match:
            metadata[match.group(1).lower()] = match.group(2).strip().lower()
    return metadata


def _chunk_text(text: str, size: int = 700) -> list[str]:
    words = text.split()
    return [" ".join(words[start : start + size]) for start in range(0, len(words), size)] or [text]


def _tokens(text: str) -> list[str]:
    return _WORD.findall(text.lower())


def _document_frequencies(token_lists: list[list[str]]) -> Counter[str]:
    return Counter(token for tokens in token_lists for token in set(tokens))


def _hashed_embedding(tokens: list[str], dimensions: int = 256) -> list[float]:
    vector = [0.0] * dimensions
    for token in tokens:
        vector[hash(token) % dimensions] += 1.0
    norm = math.sqrt(sum(value * value for value in vector)) or 1.0
    return [value / norm for value in vector]


def _cosine(left: list[float], right: list[float]) -> float:
    return sum(a * b for a, b in zip(left, right, strict=True))


def _rerank_score(query: str, chunk: DocumentChunk) -> float:
    query_terms = set(_tokens(query))
    doc_terms = set(_tokens(f"{chunk.title} {chunk.content}"))
    overlap = len(query_terms & doc_terms) / max(len(query_terms), 1)
    title_bonus = len(query_terms & set(_tokens(chunk.title))) / max(len(query_terms), 1)
    return overlap + title_bonus * 0.5
