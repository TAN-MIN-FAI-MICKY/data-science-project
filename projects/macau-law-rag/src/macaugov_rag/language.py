from __future__ import annotations

"""Language identification for the three-language delivery contract.

The previous detector answered "en" for every question without a CJK
character. A Portuguese question about renewing an identity card therefore took
the English retrieval path and was answered with an unrelated phytosanitary
certificate page at confidence 0.55, which is a wrong answer wearing the
costume of a correct one. Portuguese is an official language of Macau, so that
question has to be refused, not guessed.

Only signals that are decidable offline are used: script (kana, hangul,
Cyrillic, Arabic, Thai), CJK variant characters, and Latin function words with
diacritics. Nothing here calls a model, so the answer is deterministic.
"""

import re

from .models import Language

# Latin languages the corpus does not hold. They are detected so that the
# service can say "not supported yet" instead of answering in a language the
# user did not ask in.
PORTUGUESE = "pt"
SUPPORTED_LANGUAGES: tuple[str, ...] = ("zh-hant", "zh-hans", "en")

_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)

_TRADITIONAL_HINTS = set("門罰繳麼證務車區國時間這個嗎續辦處點號學習營業稅開發關係為與應條華別")
_SIMPLIFIED_HINTS = set("门罚缴么证务车区国时间这个吗续办处点号学习营业税开发关系为与应")

# Function words that carry almost no content but a strong language signature.
# A word that is ordinary in two of these languages is deliberately left out.
_PT_WORDS = {
    "qual", "quais", "quando", "obrigado", "obrigada", "não", "nao", "dos",
    "das", "um", "uma", "são", "sao", "à", "às", "ao", "pelo", "pela",
    "horário", "horario", "serviços", "servicos", "documento", "documentos",
    "bilhete", "identidade", "renovar", "funcionamento", "qualquer", "também",
}
_ES_WORDS = {
    "cómo", "cuál", "cuáles", "dónde", "cuándo", "qué", "está", "están",
    "hola", "gracias", "el", "la", "los", "las", "del", "una", "son", "puedo",
    "quiero", "tengo", "billete", "horario", "favor", "por", "es", "que",
    "información", "informacion", "documento", "puede",
}
_FR_WORDS = {
    "comment", "pourquoi", "quel", "quelle", "combien", "où", "est-ce",
    "bonjour", "merci", "avec", "pour", "dans", "les", "des", "une", "du",
    "vous", "nous", "je", "s'il", "au", "le", "la", "un", "est", "qui",
    "sur", "pas", "renouveler", "billet",
}
_EN_WORDS = {
    "the", "what", "how", "is", "of", "for", "and", "are", "can", "do",
    "does", "to", "in", "on", "where", "when", "which", "why", "would",
    "should", "my", "an", "it", "this", "that", "with", "need", "apply",
    "fee", "card", "renew", "renewal", "service", "services",
}

# Diacritics that belong to one language in this domain. ã/õ are Portuguese,
# ñ and the inverted marks are Spanish, è/ê/ù are French. Plain é/á/ó/ç are
# shared by Portuguese and Spanish and only count as "not English".
_PT_DIACRITICS = "ãõÃÕ"
_ES_DIACRITICS = "ñÑ¿¡"
_FR_DIACRITICS = "èêùÈÊÙœ"
_SHARED_DIACRITICS = "áéíóúâôàçÁÉÍÓÚÂÔÀÇ"


def _script_language(question: str) -> str | None:
    """Return the language implied by a non-Latin, non-CJK script, if any."""
    for character in question:
        code = ord(character)
        if 0x3040 <= code <= 0x30FF:
            return "ja"
        if 0xAC00 <= code <= 0xD7AF:
            return "ko"
        if 0x0400 <= code <= 0x04FF:
            return "ru"
        if 0x0600 <= code <= 0x06FF:
            return "ar"
        if 0x0E00 <= code <= 0x0E7F:
            return "th"
    return None


def _cjk_language(cjk: list[str]) -> Language:
    traditional_score = sum(character in _TRADITIONAL_HINTS for character in cjk)
    simplified_score = sum(character in _SIMPLIFIED_HINTS for character in cjk)
    if simplified_score > traditional_score:
        return "zh-hans"
    return "zh-hant"


def _latin_language(question: str) -> str:
    """Separate Portuguese, Spanish and French from English.

    A single accented letter is not decisive: official English pages quote
    Portuguese proper nouns. Two independent signals, and a score that beats
    the English one, are required before a question is taken out of English.
    """
    lowered = question.lower()
    words = _WORD.findall(lowered)
    scores = {
        "pt": sum(word in _PT_WORDS for word in words),
        "es": sum(word in _ES_WORDS for word in words),
        "fr": sum(word in _FR_WORDS for word in words),
        "en": sum(word in _EN_WORDS for word in words),
    }
    scores["pt"] += 2 * sum(character in _PT_DIACRITICS for character in lowered)
    scores["es"] += 2 * sum(character in _ES_DIACRITICS for character in lowered)
    scores["fr"] += 2 * sum(character in _FR_DIACRITICS for character in lowered)
    shared = sum(character in _SHARED_DIACRITICS for character in lowered)
    if shared:
        # Shared diacritics exclude English but do not choose among the
        # Romance languages, so they lift every non-English candidate.
        for language in ("pt", "es", "fr"):
            scores[language] += shared
    language = max(("pt", "es", "fr"), key=lambda item: (scores[item], item))
    if scores[language] >= 2 and scores[language] > scores["en"]:
        return language
    return "en"


def detect_language(question: str) -> str:
    """Return the language tag of a question, including unsupported ones."""
    script = _script_language(question)
    if script is not None:
        return script
    cjk = [character for character in question if "\u3400" <= character <= "\u9fff"]
    if cjk:
        return _cjk_language(cjk)
    if not _WORD.search(question):
        # No letters at all: a digit, a code or pure punctuation. There is no
        # language to detect, and the caller's own content check decides.
        return "en"
    return _latin_language(question)


def is_supported(language: str | None, supported: tuple[str, ...]) -> bool:
    return language is not None and language in supported


def refusal_language(question: str, supported: tuple[str, ...], default: Language) -> Language:
    """Pick the language to write a refusal in.

    The refusal must never come back in a language the user did not use. When
    the question's own language is supported it is used; otherwise the project
    default is used, which is Traditional Chinese for these three projects.
    """
    detected = detect_language(question)
    if detected in supported and detected in SUPPORTED_LANGUAGES:
        return detected
    return default

def has_question_content(question: str) -> bool:
    """False when removing whitespace and punctuation leaves nothing.

    An empty question is not "a language this release does not support": the
    law project answered "" and "？" with an English note saying only
    Traditional Chinese is supported, which blamed the user for asking in a
    different language when the user had asked nothing at all.
    """
    return bool(_WORD.search(question))
