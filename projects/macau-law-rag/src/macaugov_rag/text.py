from __future__ import annotations

import re

_PUNCTUATION = re.compile(r"[^\w\u3400-\u9fff]+", re.UNICODE)
_CJK = re.compile(r"[\u3400-\u9fff]")


def normalize_text(value: str) -> str:
    """Normalize whitespace and punctuation while retaining CJK characters."""
    value = value.replace("\u3000", " ").lower()
    value = _PUNCTUATION.sub(" ", value)
    return " ".join(value.split())


def tokenize(value: str) -> list[str]:
    """Tokenize Latin words and CJK bigrams for a small multilingual baseline.

    Character unigrams are too permissive for Chinese government queries: an
    unrelated document can share common characters such as ``的`` or ``会``.
    Bigrams keep the baseline dependency-free while making lexical evidence
    more meaningful. A production tokenizer can replace this function later.
    """
    value = re.sub(
        r"(?<!\d)(\d{1,4})/(\d{2,4})(?!\d)",
        lambda match: f" lawid_{match.group(1)}_{match.group(2)} ",
        value,
    )
    normalized = normalize_text(value)
    tokens: list[str] = []
    for part in normalized.split():
        if _CJK.search(part):
            if len(part) == 1:
                continue
            tokens.extend(part[index : index + 2] for index in range(len(part) - 1))
        else:
            tokens.append(part)
    return tokens
