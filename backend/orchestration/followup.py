"""Deterministic follow-up resolution against the conversation history.

Multi-turn memory has to do something real: a question like "and the second
one?" carries almost no retrievable content on its own.  This module decides —
without a model, and therefore reproducibly — whether a new question is a
follow-up, and if so builds the retrieval query from the previous user turn.

It only ever *widens* the retrieval query; the answer is still generated from
retrieved document evidence and verified against it, so conversation history
cannot become a source of facts that the documents do not contain.
"""

from __future__ import annotations

import re
from typing import Iterable, Mapping, Sequence

#: Short fragments with no named subject can refer to the preceding turn.
MAX_FOLLOWUP_WORDS = 6

#: Openers that mark a continuation by themselves.
FOLLOWUP_CUES: tuple[str, ...] = (
    "and ",
    "also ",
    "what about",
    "how about",
    "how so",
    "then ",
    "else",
    "it ",
    "its ",
    "that ",
    "those ",
    "these ",
    "they ",
    "them ",
    "the same",
    "more on",
    "explain that",
    "elaborate",
    "go on",
    "continue",
)

_DIRECT_REQUEST = re.compile(
    r"^(?:please\s+)?(?:(?:can|could|would)\s+you\s+)?"
    r"(?:(?:with|using)\s+(?:(?:a|an|neat|clear|labelled|labeled)\s+){0,4}diagrams?[,\s]+)?"
    r"(?:explain|describe|define|discuss|compare|contrast|evaluate|identify|list|name|give|state|"
    r"what|which|who|where|when|how|why|is|are|does|do|did)\s+(.+)",
)
_REFERENCE_WORDS = frozenset("it its they their them this that these those".split())
_LEADING_REFERENCE = re.compile(
    r"^(?:(?:the|about|what|how|why|does|do|did|is|are|can|could|will|would|was|were)\s+){0,3}"
    r"(?:it|its|they|their|them|this|that|these|those|former|latter|above|previous)\b"
)
_REQUEST_WORDS = frozenset(
    "a an the about of on to and or is are do does did was were can could would be in with for any "
    "one two three four five six seven eight nine ten eleven twelve first second third next last "
    "point points example examples type types kind kinds detail details more briefly other again "
    "definition working principle advantages disadvantages difference reason reasons happen mean".split(),
)
_STEP_REFERENCE = re.compile(
    r"\b(?:(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|next|last|final|"
    r"\d+(?:st|nd|rd|th))\s+steps?|step\s+\d+)\b"
)
_STEP_REQUEST_WORDS = _REQUEST_WORDS | frozenset(
    "work works happened happens what how why when will should process sequence".split(),
)

#: Upper bound for the composed retrieval query, so a long previous turn cannot
#: dominate retrieval or the embedding window.
MAX_RETRIEVAL_QUERY_CHARS = 600


def _content(turn: object) -> str:
    if isinstance(turn, Mapping):
        return str(turn.get("content", "") or "")
    return str(getattr(turn, "content", "") or "")


def _role(turn: object) -> str:
    if isinstance(turn, Mapping):
        return str(turn.get("role", "") or "").strip().lower()
    return str(getattr(turn, "role", "") or "").strip().lower()


def last_user_question(history: Sequence[object]) -> str:
    """The most recent user turn, or ``""`` when there is none."""
    for turn in reversed(list(history)):
        if _role(turn) == "user":
            text = _content(turn).strip()
            if text:
                return text
    return ""


def is_followup(question: str) -> bool:
    """Whether ``question`` reads as a continuation of the previous turn."""
    text = question.strip().lower()
    if not text:
        return False
    if any(text.startswith(cue) for cue in FOLLOWUP_CUES):
        return True
    short = len(text.split()) <= MAX_FOLLOWUP_WORDS
    direct = _DIRECT_REQUEST.match(text)
    if direct:
        subject = direct.group(1)
        words = set(re.findall(r"[^\W\d_]\w*", subject))
        if _LEADING_REFERENCE.match(subject) or (short and words & _REFERENCE_WORDS):
            return True
        if _STEP_REFERENCE.search(subject):
            remainder = set(re.findall(r"[^\W\d_]\w*", _STEP_REFERENCE.sub("", subject)))
            if remainder <= _STEP_REQUEST_WORDS:
                return True
        if words - _REQUEST_WORDS:
            return False
    return short


def resolve_followup(question: str, history: Iterable[object]) -> tuple[str, bool]:
    """Return ``(retrieval_query, resolved)`` for this turn.

    ``resolved`` is true only when a previous user question was actually
    prepended; it is reported to the client so the behaviour is visible rather
    than implicit.
    """
    clean = question.strip()
    previous = last_user_question(list(history))
    if not previous or not is_followup(clean):
        return clean, False

    if previous.lower() == clean.lower():
        return clean, False

    combined = f"{previous} {clean}".strip()
    if len(combined) > MAX_RETRIEVAL_QUERY_CHARS:
        combined = combined[:MAX_RETRIEVAL_QUERY_CHARS].rstrip()
    return combined, True


__all__ = [
    "FOLLOWUP_CUES",
    "MAX_FOLLOWUP_WORDS",
    "MAX_RETRIEVAL_QUERY_CHARS",
    "is_followup",
    "last_user_question",
    "resolve_followup",
]
