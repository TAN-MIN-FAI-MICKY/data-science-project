from __future__ import annotations

import math
import os
import re
from collections.abc import Iterable
from functools import lru_cache
from typing import Protocol

from .multilingual import query_term_sets
from .retrieval import RetrievedChunk
from .text import normalize_text, tokenize
from .vector import embedding_text, quiet_model_loading


class Reranker(Protocol):
    def rerank(self, question: str, results: Iterable[RetrievedChunk]) -> list[RetrievedChunk]: ...


def duration_heading_matches(question: str, text: str) -> bool:
    """Match both a duration request and its topic against an article heading."""
    heading = re.match(r"第[^\n]+條\s*\n([^\n]+)", text)
    intent = re.search(r"(?:多少|幾多|幾)(?:個)?(?:工作)?[日天年月]|多長|多久|日數|天數|期限|時長|期間", question)
    if not intent or not heading:
        return False
    # A period mentioned inside an activity heading is not its length.
    length_heading = re.fullmatch(r"(.+?)(?:期間|日數|天數|期限|時長|時間)", heading[1].strip())
    entitlement_heading = re.fullmatch(r"(.+?)權", heading[1].strip())
    matched = length_heading or entitlement_heading
    query_topics = set().union(*query_term_sets(question))
    if not matched or not (query_topics & set(tokenize(matched[1]))):
        return False
    if length_heading:
        return True
    # Rights headings need actual quantified duration evidence for that topic.
    quantity = r"[零〇一二兩三四五六七八九十百千\d]+(?:個)?(?:工作)?[日天年月]"
    return bool(re.search(quantity + r"\s*(?:的)?\s*" + re.escape(matched[1]), text[heading.end():]))


class LexicalReranker:
    """Small deterministic reranker used when a neural reranker is unavailable."""

    def rerank(self, question: str, results: Iterable[RetrievedChunk]) -> list[RetrievedChunk]:
        question_normalized = normalize_text(question)
        query_tokens = set(tokenize(question))
        reranked: list[RetrievedChunk] = []
        for result in results:
            text_normalized = normalize_text(result.chunk.text)
            exact_phrase = 0.15 if question_normalized and question_normalized in text_normalized else 0.0
            token_overlap = len(query_tokens & set(tokenize(result.chunk.text))) / max(len(query_tokens), 1)
            title_overlap = len(query_tokens & set(tokenize(result.chunk.title))) / max(len(query_tokens), 1)
            # Duration questions share many body words with pay/protection
            # articles. The article heading identifies the requested aspect;
            # never use availability of historical data as a ranking signal.
            aspect = 0.18 if duration_heading_matches(question, result.chunk.text) else 0.0
            score = min(1.0, result.score * 0.7 + token_overlap * 0.2 + title_overlap * 0.1 + exact_phrase + aspect)
            reranked.append(RetrievedChunk(chunk=result.chunk, score=score))
        reranked.sort(key=lambda item: (-item.score, item.chunk.chunk_id))
        return reranked


class CrossEncoderReranker:
    """Optional neural cross-encoder reranker from Sentence Transformers."""

    def __init__(self, model_name: str, *, local_files_only: bool = False) -> None:
        self.model_name = model_name
        self.local_files_only = local_files_only

    @property
    def _model(self):
        return _cross_encoder(self.model_name, self.local_files_only)

    def rerank(self, question: str, results: Iterable[RetrievedChunk]) -> list[RetrievedChunk]:
        candidates = list(results)
        if not candidates:
            return []
        pairs = [(question, embedding_text(item.chunk)[:4000]) for item in candidates]
        raw_scores = self._model.predict(pairs, batch_size=16, show_progress_bar=False)
        reranked: list[RetrievedChunk] = []
        for item, raw in zip(candidates, raw_scores, strict=True):
            value = float(raw)
            neural_score = 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, value))))
            score = 0.7 * neural_score + 0.3 * item.score
            reranked.append(RetrievedChunk(chunk=item.chunk, score=score))
        reranked.sort(key=lambda item: (-item.score, item.chunk.chunk_id))
        return reranked


@lru_cache(maxsize=1)
def _cross_encoder(model_name: str, local_files_only: bool):
    try:
        import torch
        from sentence_transformers import CrossEncoder
    except ImportError as exc:
        raise RuntimeError("Neural reranking requires `pip install -e '.[semantic]'`") from exc
    # Models have different default activations. Always request logits so the
    # single sigmoid above cannot accidentally be applied twice.
    torch.set_num_threads(min(4, os.cpu_count() or 1))
    quiet_model_loading()
    return CrossEncoder(model_name, local_files_only=local_files_only, trust_remote_code=False,
                        max_length=512, activation_fn=torch.nn.Identity())
