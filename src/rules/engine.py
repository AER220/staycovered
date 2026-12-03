"""src/rules/engine.py — Deterministic exemption rules engine.

No LLM calls.  Loads ``exemption_rules.yaml`` once at import time.
Input: a dict mapping category ``id`` to one of ``"yes"``, ``"no"``,
or ``"not_sure"``.

Logic:
  * ``"not_sure"`` is **never** treated as ``"yes"``.
  * If ANY category with ``exempt: true`` has answer ``"yes"``, the result
    is ``exempt=True``.  All matching categories are collected; the engine
    does NOT stop at the first match.
  * Any ``not_sure`` answers are recorded in the result so the caller can
    tell the user to ask a navigator about those questions.
  * If no exempt category matches, the result is ``exempt=False``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml

_RULES_PATH = Path(__file__).parent / "exemption_rules.yaml"

AnswerValue = Literal["yes", "no", "not_sure"]


@dataclass
class MatchedCategory:
    """A single category that matched the user's answers."""

    id: str
    explanation_en: str
    explanation_es: str
    what_to_bring_en: str
    what_to_bring_es: str
    source_id: str
    source_section: str
    source_page: str


@dataclass
class ExemptionResult:
    """Result returned by :func:`evaluate`."""

    exempt: bool
    matched_categories: list[MatchedCategory] = field(default_factory=list)
    not_sure_ids: list[str] = field(default_factory=list)
    not_exempt_note_en: str = ""
    not_exempt_note_es: str = ""


@lru_cache(maxsize=1)
def _load_rules() -> tuple[list[dict], str, str]:
    """Load and parse ``exemption_rules.yaml``.  Cached after first call.

    Returns ``(categories, not_exempt_note_en, not_exempt_note_es)``.
    """
    with _RULES_PATH.open(encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    note_en = data.get("not_exempt_note_en", "").strip()
    note_es = data.get("not_exempt_note_es", "").strip()
    return data["categories"], note_en, note_es


def evaluate(answers: dict[str, AnswerValue]) -> ExemptionResult:
    """Evaluate the user's answers against the exemption rules.

    Parameters
    ----------
    answers:
        Map of ``{category_id: answer}`` where answer is one of
        ``"yes"``, ``"no"``, or ``"not_sure"``.
        Missing keys are treated as ``"no"``.

    Returns
    -------
    ExemptionResult
        ``exempt=True`` if any exempt category was answered ``"yes"``.
        ``matched_categories`` lists all matching categories.
        ``not_sure_ids`` lists the ids of unanswered / uncertain questions.
        When ``exempt=False``, ``not_exempt_note_en`` / ``not_exempt_note_es``
        carry the sourced note about educational programs counting as hours
        (not an exemption).
    """
    categories, note_en, note_es = _load_rules()
    matched: list[MatchedCategory] = []
    not_sure: list[str] = []

    for cat in categories:
        cat_id: str = cat["id"]
        answer = answers.get(cat_id, "no")

        if answer == "not_sure":
            not_sure.append(cat_id)
            continue  # not_sure is never yes

        if answer == "yes" and cat.get("exempt", False):
            source = cat.get("source", {})
            matched.append(
                MatchedCategory(
                    id=cat_id,
                    explanation_en=cat.get("explanation_en", ""),
                    explanation_es=cat.get("explanation_es", ""),
                    what_to_bring_en=cat.get("what_to_bring_en", ""),
                    what_to_bring_es=cat.get("what_to_bring_es", ""),
                    source_id=source.get("source_id", ""),
                    source_section=source.get("section", ""),
                    source_page=source.get("page", ""),
                )
            )

    return ExemptionResult(
        exempt=bool(matched),
        matched_categories=matched,
        not_sure_ids=not_sure,
        not_exempt_note_en=note_en if not matched else "",
        not_exempt_note_es=note_es if not matched else "",
    )
