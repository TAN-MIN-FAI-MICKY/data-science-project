from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass
from typing import Protocol

from .models import DocumentChunk
from .multilingual import query_term_sets
from .text import tokenize


@dataclass(frozen=True)
class RetrievedChunk:
    chunk: DocumentChunk
    score: float


def unique_document_results(results: list[RetrievedChunk], limit: int | None = None) -> list[RetrievedChunk]:
    """Keep the highest-ranked chunk per source document."""
    unique: list[RetrievedChunk] = []
    seen: set[str] = set()
    for result in results:
        if result.chunk.document_id in seen:
            continue
        seen.add(result.chunk.document_id)
        unique.append(result)
        if limit is not None and len(unique) >= limit:
            break
    return unique


def unique_article_results(results: list[RetrievedChunk], limit: int | None = None) -> list[RetrievedChunk]:
    """Deduplicate windows of an article without discarding other articles of its law."""
    unique = []
    seen = set()
    for result in results:
        key = (result.chunk.document_id, result.chunk.section or result.chunk.chunk_id)
        if key in seen:
            continue
        seen.add(key)
        unique.append(result)
        if limit is not None and len(unique) >= limit:
            break
    return unique


class Retriever(Protocol):
    def search(self, question: str, top_k: int = 5, language: str | None = None) -> list[RetrievedChunk]: ...


class KeywordRetriever:
    """A deterministic keyword baseline with title and active-version boosts."""

    def __init__(self, chunks: list[DocumentChunk]) -> None:
        self._chunks = chunks

    def search(self, question: str, top_k: int = 5, language: str | None = None) -> list[RetrievedChunk]:
        query_variants = query_term_sets(question)
        if not query_variants:
            return []
        results: list[RetrievedChunk] = []
        for chunk in self._chunks:
            if language and chunk.language != language:
                continue
            content_tokens = set(tokenize(chunk.text))
            title_tokens = set(tokenize(chunk.title))
            variant_scores: list[float] = []
            for variant_index, query_tokens in enumerate(query_variants):
                overlap = query_tokens & content_tokens
                if not overlap:
                    continue
                if variant_index and len(overlap) / len(query_tokens) < 0.66:
                    continue
                score = len(overlap) / len(query_tokens)
                score += 0.15 * len(query_tokens & title_tokens) / max(len(query_tokens), 1)
                variant_scores.append(score)
            if not variant_scores:
                continue
            score = max(variant_scores)
            if chunk.status == "active":
                score += 0.05
            if score > 0:
                results.append(RetrievedChunk(chunk=chunk, score=min(score, 1.0)))
        results.sort(key=lambda item: (-item.score, item.chunk.chunk_id))
        return results[:top_k]


class BM25Retriever:
    """Dependency-free BM25 baseline for multilingual lexical retrieval."""

    def __init__(self, chunks: list[DocumentChunk], k1: float = 1.5, b: float = 0.75) -> None:
        if k1 <= 0 or not 0 <= b <= 1:
            raise ValueError("BM25 requires k1 > 0 and 0 <= b <= 1")
        self._chunks = chunks
        self._k1 = k1
        self._b = b
        self._tokens = [tokenize(chunk.text) for chunk in chunks]
        self._term_counts = [Counter(tokens) for tokens in self._tokens]
        self._doc_lengths = [len(tokens) for tokens in self._tokens]
        self._avgdl = sum(self._doc_lengths) / len(self._doc_lengths) if self._doc_lengths else 0.0
        document_frequency: Counter[str] = Counter()
        for counts in self._term_counts:
            document_frequency.update(counts.keys())
        self._idf = {
            term: math.log(1 + (len(chunks) - frequency + 0.5) / (frequency + 0.5))
            for term, frequency in document_frequency.items()
        }

    def search(self, question: str, top_k: int = 5, language: str | None = None) -> list[RetrievedChunk]:
        query_variants = query_term_sets(question)
        if not query_variants or not self._chunks:
            return []
        results: list[RetrievedChunk] = []
        for original_index, chunk in enumerate(self._chunks):
            if language and chunk.language != language:
                continue
            counts = self._term_counts[original_index]
            length = self._doc_lengths[original_index]
            denominator_base = (
                self._k1 * (1 - self._b + self._b * length / self._avgdl)
                if self._avgdl
                else self._k1
            )
            raw_scores: list[float] = []
            for variant_index, variant in enumerate(query_variants):
                overlap = variant & set(counts)
                if not overlap:
                    continue
                if variant_index and len(overlap) / len(variant) < 0.66:
                    continue
                raw_score = 0.0
                for term in overlap:
                    frequency = counts[term]
                    raw_score += self._idf.get(term, 0.0) * (frequency * (self._k1 + 1)) / (frequency + denominator_base)
                title_overlap = set(tokenize(chunk.title)) & variant
                raw_score += 0.15 * len(title_overlap) / max(len(variant), 1)
                raw_scores.append(raw_score)
            if not raw_scores:
                continue
            raw_score = max(raw_scores)
            if chunk.status == "active":
                raw_score += 0.05
            score = raw_score / (1 + raw_score)
            results.append(RetrievedChunk(chunk=chunk, score=score))
        results.sort(key=lambda item: (-item.score, item.chunk.chunk_id))
        return results[:top_k]


class TfidfRetriever:
    """Sparse TF-IDF cosine baseline used as a local vector-style comparator."""

    def __init__(self, chunks: list[DocumentChunk]) -> None:
        self._chunks = chunks
        self._term_counts = [Counter(tokenize(chunk.text)) for chunk in chunks]
        document_frequency: Counter[str] = Counter()
        for counts in self._term_counts:
            document_frequency.update(counts.keys())
        self._idf = {
            term: math.log((1 + len(chunks)) / (1 + frequency)) + 1.0
            for term, frequency in document_frequency.items()
        }
        self._vectors = [self._vector(counts) for counts in self._term_counts]

    def _vector(self, counts: Counter[str]) -> dict[str, float]:
        return {term: frequency * self._idf.get(term, 0.0) for term, frequency in counts.items()}

    @staticmethod
    def _cosine(left: dict[str, float], right: dict[str, float]) -> float:
        if not left or not right:
            return 0.0
        overlap = set(left) & set(right)
        numerator = sum(left[term] * right[term] for term in overlap)
        left_norm = math.sqrt(sum(value * value for value in left.values()))
        right_norm = math.sqrt(sum(value * value for value in right.values()))
        return numerator / (left_norm * right_norm) if left_norm and right_norm else 0.0

    def search(self, question: str, top_k: int = 5, language: str | None = None) -> list[RetrievedChunk]:
        query_vectors = [
            self._vector(Counter(variant))
            for variant in query_term_sets(question)
        ]
        query_vectors = [vector for vector in query_vectors if vector]
        if not query_vectors:
            return []
        results: list[RetrievedChunk] = []
        for index, chunk in enumerate(self._chunks):
            if language and chunk.language != language:
                continue
            scored_vectors = [
                (variant_index, query_vector)
                for variant_index, query_vector in enumerate(query_vectors)
                if variant_index == 0
                or len(set(query_vector) & set(self._vectors[index])) / len(query_vector) >= 0.66
            ]
            scores = [self._cosine(query_vector, self._vectors[index]) for _, query_vector in scored_vectors]
            if not scores:
                continue
            score = max(scores)
            if score <= 0:
                continue
            title_tokens = set(tokenize(chunk.title))
            title_boost = max(
                0.15 * len(title_tokens & set(query_vector)) / max(len(query_vector), 1)
                for query_vector in query_vectors
            )
            score = min(1.0, score + title_boost)
            results.append(RetrievedChunk(chunk=chunk, score=score))
        results.sort(key=lambda item: (-item.score, item.chunk.chunk_id))
        return results[:top_k]


class HybridRetriever:
    """Weighted score fusion over retrievers sharing the Retriever protocol."""

    def __init__(self, retrievers: list[tuple[Retriever, float]]) -> None:
        if not retrievers or any(weight <= 0 for _, weight in retrievers):
            raise ValueError("HybridRetriever requires at least one positive retriever weight")
        self._retrievers = retrievers

    @property
    def _chunks(self) -> list[DocumentChunk]:
        """Expose the indexed chunks so a service built from this retriever alone
        still sees the whole page, not the 120-character chunk it retrieved."""
        seen: dict[str, DocumentChunk] = {}
        for retriever, _ in self._retrievers:
            for chunk in getattr(retriever, "_chunks", []) or []:
                seen.setdefault(chunk.chunk_id, chunk)
        return list(seen.values())

    def search_scoped(self, question: str, document_ids: set[str], top_k: int = 5,
                      language: str | None = None) -> list[RetrievedChunk]:
        """Apply document identity before truncation in each candidate source.

        Local retrievers already score their whole index; retaining those scores
        until after the identity filter prevents unrelated references crowding
        the named law out. No source identity bonus changes relevance scores.
        """
        return self._search(question, top_k, language, document_ids)

    def search(self, question: str, top_k: int = 5, language: str | None = None) -> list[RetrievedChunk]:
        return self._search(question, top_k, language, None)

    def _search(self, question: str, top_k: int, language: str | None,
                document_ids: set[str] | None) -> list[RetrievedChunk]:
        combined: dict[str, tuple[DocumentChunk, float]] = {}
        weight_sum = sum(weight for _, weight in self._retrievers)
        for retriever, weight in self._retrievers:
            limit = max(top_k, 10, len(getattr(retriever, "_chunks", []))) if document_ids is not None else max(top_k, 10)
            candidates = retriever.search(question, top_k=limit, language=language)
            if document_ids is not None:
                candidates = [item for item in candidates if item.chunk.document_id in document_ids][:max(top_k, 10)]
            for result in candidates:
                prior_chunk, prior_score = combined.get(result.chunk.chunk_id, (result.chunk, 0.0))
                combined[result.chunk.chunk_id] = (prior_chunk, prior_score + weight * result.score)
        results = [
            RetrievedChunk(chunk=chunk, score=score / weight_sum)
            for chunk, score in combined.values()
        ]
        results.sort(key=lambda item: (-item.score, item.chunk.chunk_id))
        return results[:top_k]


def build_retriever(chunks: list[DocumentChunk], kind: str = "hybrid", dense_config=None) -> Retriever:
    """Construct a local retriever by stable name for CLI and API selection."""
    if kind == "keyword":
        return KeywordRetriever(chunks)
    if kind == "bm25":
        return BM25Retriever(chunks)
    if kind == "tfidf":
        return TfidfRetriever(chunks)
    if kind == "hybrid":
        return HybridRetriever(
            [
                (BM25Retriever(chunks), 0.55),
                (TfidfRetriever(chunks), 0.25),
                (KeywordRetriever(chunks), 0.20),
            ]
        )
    if kind == "dense":
        from .vector import (
            DenseConfig,
            QdrantDenseRetriever,
            SentenceTransformerRetriever,
        )

        config = dense_config or DenseConfig()
        if config.qdrant_url:
            return QdrantDenseRetriever(chunks, config)
        return SentenceTransformerRetriever(chunks, config)
    if kind == "semantic-hybrid":
        from .vector import DenseConfig

        dense = build_retriever(chunks, "dense", dense_config=dense_config or DenseConfig())
        return HybridRetriever(
            [
                (dense, 0.40),
                (BM25Retriever(chunks), 0.30),
                (TfidfRetriever(chunks), 0.20),
                (KeywordRetriever(chunks), 0.10),
            ]
        )
    raise ValueError(f"Unknown retriever: {kind}")
