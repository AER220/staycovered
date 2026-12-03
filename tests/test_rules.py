"""tests/test_rules.py — Tests for the exemption rules engine and API endpoints.

Scenarios:
1. Each of the 14 exempt categories as the only "yes" → exempt=True, matched.
2. Multiple "yes" answers → all matched categories returned (no early stop).
3. All "no" answers → not_exempt.
4. "not_sure" answers → recorded in not_sure_ids, NOT counted as yes.
5. Engine is deterministic and imports no LLM.
6. AI cannot change a not_exempt result into exempt (Guardian fallback).
7. not_exempt result carries the sourced educational-program note.
8. snap_work: SNAP alone (without "subject to work requirements") is not a match.
9. inmate_or_released: released 3 months ago is a match.
10. GET /api/exempt-questions returns all questions with EN and ES.
11. POST /api/check-exempt with LLM mocked → correct result shape.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from src.rules.engine import _load_rules, evaluate

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_ALL_IDS = [
    "pregnant",
    "under_19",
    "age_65_or_older",
    "medically_frail",
    "medicare_a_or_b",
    "tribal_member",
    "caregiver_child_or_disabled",
    "vet_total_disability",
    "snap_work",
    "pa_ca_work",
    "substance_treatment",
    "inmate_or_released",
    "currently_in_foster_care",
    "aged_out_foster_under_26",
]


def _only(cat_id: str) -> dict:
    """Return answers dict with only *cat_id* set to 'yes', rest 'no'."""
    return {cid: "yes" if cid == cat_id else "no" for cid in _ALL_IDS}


def _clear_cache() -> None:
    """Clear the lru_cache on _load_rules so the new YAML is picked up."""
    _load_rules.cache_clear()


# ---------------------------------------------------------------------------
# Engine unit tests — no LLM
# ---------------------------------------------------------------------------


class TestEngineEachCategory:
    """Every exempt category, as the sole 'yes', must produce exempt=True."""

    @pytest.mark.parametrize("cat_id", _ALL_IDS)
    def test_single_yes_is_exempt(self, cat_id: str) -> None:
        result = evaluate(_only(cat_id))
        assert result.exempt is True, f"Expected exempt for category '{cat_id}'"
        assert len(result.matched_categories) == 1
        assert result.matched_categories[0].id == cat_id

    @pytest.mark.parametrize("cat_id", _ALL_IDS)
    def test_single_yes_has_source(self, cat_id: str) -> None:
        """Every matched category must carry a source section."""
        result = evaluate(_only(cat_id))
        cat = result.matched_categories[0]
        assert cat.source_section, f"Missing source_section for '{cat_id}'"

    @pytest.mark.parametrize("cat_id", _ALL_IDS)
    def test_single_yes_source_has_139_stat_or_ny_page(self, cat_id: str) -> None:
        """Every source section must cite '139 Stat.' or the NY page."""
        result = evaluate(_only(cat_id))
        cat = result.matched_categories[0]
        has_stat = "139 Stat." in cat.source_section
        has_ny = "nystateofhealth.ny.gov" in cat.source_section or (
            "NY State of Health" in cat.source_section
        )
        assert has_stat or has_ny, (
            f"source_section for '{cat_id}' must cite '139 Stat.' or the NY page; "
            f"got: {cat.source_section!r}"
        )

    @pytest.mark.parametrize("cat_id", _ALL_IDS)
    def test_single_yes_has_explanation(self, cat_id: str) -> None:
        """Every matched category must carry EN and ES explanations."""
        result = evaluate(_only(cat_id))
        cat = result.matched_categories[0]
        assert cat.explanation_en, f"Missing explanation_en for '{cat_id}'"
        assert cat.explanation_es, f"Missing explanation_es for '{cat_id}'"

    @pytest.mark.parametrize("cat_id", _ALL_IDS)
    def test_single_yes_has_what_to_bring(self, cat_id: str) -> None:
        """Every matched category must carry what_to_bring in EN and ES."""
        result = evaluate(_only(cat_id))
        cat = result.matched_categories[0]
        assert cat.what_to_bring_en, f"Missing what_to_bring_en for '{cat_id}'"
        assert cat.what_to_bring_es, f"Missing what_to_bring_es for '{cat_id}'"


class TestEngineMultipleYes:
    def test_all_yes_returns_all_categories(self) -> None:
        """When all categories are 'yes', all are returned (no early stop)."""
        answers = {cid: "yes" for cid in _ALL_IDS}
        result = evaluate(answers)
        assert result.exempt is True
        matched_ids = {c.id for c in result.matched_categories}
        assert matched_ids == set(_ALL_IDS)

    def test_two_yes_returns_both(self) -> None:
        """Two 'yes' answers yield exactly two matched categories."""
        answers = {cid: "no" for cid in _ALL_IDS}
        answers["pregnant"] = "yes"
        answers["medically_frail"] = "yes"
        result = evaluate(answers)
        assert result.exempt is True
        matched_ids = {c.id for c in result.matched_categories}
        assert matched_ids == {"pregnant", "medically_frail"}


class TestEngineAllNo:
    def test_all_no_returns_not_exempt(self) -> None:
        answers = {cid: "no" for cid in _ALL_IDS}
        result = evaluate(answers)
        assert result.exempt is False
        assert result.matched_categories == []
        assert result.not_sure_ids == []

    def test_empty_answers_returns_not_exempt(self) -> None:
        """Missing keys default to 'no'."""
        result = evaluate({})
        assert result.exempt is False


class TestNotExemptEducationalNote:
    def test_not_exempt_carries_educational_note_en(self) -> None:
        """When not exempt, not_exempt_note_en must mention §1902(xx)(2)(D)."""
        result = evaluate({cid: "no" for cid in _ALL_IDS})
        assert result.exempt is False
        assert "§1902(xx)(2)(D)" in result.not_exempt_note_en, (
            "not_exempt_note_en must cite §1902(xx)(2)(D)"
        )
        assert "139 Stat. 307" in result.not_exempt_note_en

    def test_not_exempt_carries_educational_note_es(self) -> None:
        """When not exempt, not_exempt_note_es must also cite §1902(xx)(2)(D)."""
        result = evaluate({cid: "no" for cid in _ALL_IDS})
        assert "§1902(xx)(2)(D)" in result.not_exempt_note_es

    def test_exempt_result_has_no_educational_note(self) -> None:
        """When exempt, the not_exempt_note fields must be empty."""
        result = evaluate(_only("pregnant"))
        assert result.not_exempt_note_en == ""
        assert result.not_exempt_note_es == ""

    def test_educational_note_does_not_imply_exemption(self) -> None:
        """The note text must NOT claim the user is exempt; it only explains that
        educational activity can count toward the hours requirement."""
        result = evaluate({cid: "no" for cid in _ALL_IDS})
        note = result.not_exempt_note_en.lower()
        # Must NOT affirmatively say the person "is exempt" or "are exempt"
        assert "is exempt" not in note, (
            "not_exempt_note_en must not say the person 'is exempt'"
        )
        assert "are exempt" not in note, (
            "not_exempt_note_en must not say the person 'are exempt'"
        )
        # Must say the activity CAN COUNT toward the requirement
        assert "count" in note or "meet" in note, (
            "not_exempt_note_en must clarify the educational "
            "activity counts toward hours"
        )


class TestSnapWorkEdgeCase:
    def test_snap_work_yes_is_exempt(self) -> None:
        """snap_work answered 'yes' (SNAP + subject to requirements) → exempt."""
        result = evaluate({**{cid: "no" for cid in _ALL_IDS}, "snap_work": "yes"})
        assert result.exempt is True
        assert result.matched_categories[0].id == "snap_work"

    def test_snap_alone_is_not_snap_work(self) -> None:
        """The snap_work category requires BOTH SNAP AND subject to work requirements.

        The question itself encodes this — a user who only has SNAP but is NOT
        subject to work requirements should answer 'no' to snap_work.
        Verifies the engine does not create a 'snap_only' exemption.
        """
        # Answering 'no' to snap_work (meaning they have SNAP but are not
        # subject to SNAP work requirements) must yield not_exempt.
        result = evaluate({cid: "no" for cid in _ALL_IDS})
        assert result.exempt is False
        matched_ids = {c.id for c in result.matched_categories}
        assert "snap_work" not in matched_ids

    def test_snap_work_question_mentions_subject_to(self) -> None:
        """snap_work question_en must mention 'subject to SNAP work requirements'."""
        categories, _, _ = _load_rules()
        snap = next(c for c in categories if c["id"] == "snap_work")
        q = snap["question_en"].lower()
        assert "subject to" in q, (
            "snap_work question_en must include 'subject to SNAP work requirements'"
        )


class TestInmateReleasedEdgeCase:
    def test_current_inmate_is_exempt(self) -> None:
        """Currently in jail/prison → exempt."""
        result = evaluate(
            {**{cid: "no" for cid in _ALL_IDS}, "inmate_or_released": "yes"}
        )
        assert result.exempt is True
        assert result.matched_categories[0].id == "inmate_or_released"

    def test_released_3_months_ago_is_exempt(self) -> None:
        """Released in the last 3 months → also exempt (§1902(xx)(3)(A)(ii))."""
        # The question asks "currently in jail OR released in the last 3 months"
        # so a user who was released 3 months ago answers 'yes'.
        result = evaluate(
            {**{cid: "no" for cid in _ALL_IDS}, "inmate_or_released": "yes"}
        )
        assert result.exempt is True

    def test_inmate_source_cites_3a_ii(self) -> None:
        """inmate_or_released source section must cite §1902(xx)(3)(A)(ii)."""
        categories, _, _ = _load_rules()
        cat = next(c for c in categories if c["id"] == "inmate_or_released")
        section = cat["source"]["section"]
        assert "(3)(A)(ii)" in section, (
            "inmate_or_released must cite §1902(xx)(3)(A)(ii) for 3-month release"
        )


class TestEngineNotSure:
    def test_not_sure_is_not_counted_as_yes(self) -> None:
        """'not_sure' must never produce an exemption on its own."""
        answers = {cid: "not_sure" for cid in _ALL_IDS}
        result = evaluate(answers)
        assert result.exempt is False
        assert result.matched_categories == []

    def test_not_sure_recorded_in_result(self) -> None:
        """'not_sure' answers are listed in not_sure_ids."""
        answers = {cid: "no" for cid in _ALL_IDS}
        answers["medically_frail"] = "not_sure"
        answers["under_19"] = "not_sure"
        result = evaluate(answers)
        assert "medically_frail" in result.not_sure_ids
        assert "under_19" in result.not_sure_ids

    def test_not_sure_plus_yes_still_exempt(self) -> None:
        """A 'yes' alongside 'not_sure' answers still yields exempt=True."""
        answers = {cid: "not_sure" for cid in _ALL_IDS}
        answers["pregnant"] = "yes"
        result = evaluate(answers)
        assert result.exempt is True
        assert len(result.matched_categories) == 1
        assert result.matched_categories[0].id == "pregnant"
        assert len(result.not_sure_ids) == len(_ALL_IDS) - 1

    def test_not_sure_without_yes_not_exempt(self) -> None:
        """'not_sure' on some + 'no' on others → not exempt."""
        answers = {cid: "no" for cid in _ALL_IDS}
        answers["caregiver_child_or_disabled"] = "not_sure"
        result = evaluate(answers)
        assert result.exempt is False
        assert "caregiver_child_or_disabled" in result.not_sure_ids


class TestEngineIsDeterministic:
    def test_same_inputs_same_outputs(self) -> None:
        """Engine must produce identical results on repeated calls."""
        answers = _only("vet_total_disability")
        r1 = evaluate(answers)
        r2 = evaluate(answers)
        assert r1.exempt == r2.exempt
        assert [c.id for c in r1.matched_categories] == [
            c.id for c in r2.matched_categories
        ]

    def test_no_llm_import(self) -> None:
        """The engine module must not import any LLM client."""
        import src.rules.engine as engine_mod

        engine_source = engine_mod.__file__
        assert engine_source is not None
        with open(engine_source, encoding="utf-8") as fh:
            source = fh.read()
        # Must not import client or watsonx
        assert "from src.llm" not in source
        assert "import httpx" not in source


class TestVetWording:
    def test_vet_question_says_rated_as_total_not_percent(self) -> None:
        """vet_total_disability question must say 'rated as total', not '100%'."""
        categories, _, _ = _load_rules()
        vet = next(c for c in categories if c["id"] == "vet_total_disability")
        q_en = vet["question_en"].lower()
        assert "rated as total" in q_en, (
            "vet_total_disability question_en must say 'rated as total'"
        )
        assert "100%" not in q_en, (
            "vet_total_disability question_en must not say '100%'"
        )


class TestUnder19Wording:
    def test_under_19_cites_3a_i_II_aa(self) -> None:
        """under_19 source section must cite §1902(xx)(3)(A)(i)(II)(aa)."""
        categories, _, _ = _load_rules()
        cat = next(c for c in categories if c["id"] == "under_19")
        section = cat["source"]["section"]
        assert "(3)(A)(i)(II)(aa)" in section, (
            "under_19 must cite §1902(xx)(3)(A)(i)(II)(aa)"
        )

    def test_under_19_question_says_18(self) -> None:
        """under_19 question_en must say '18 years old or younger'."""
        categories, _, _ = _load_rules()
        cat = next(c for c in categories if c["id"] == "under_19")
        q = cat["question_en"].lower()
        assert "18" in q, "under_19 question_en must mention 18"


# ---------------------------------------------------------------------------
# Exact section-citation tests for every category
# Each assert checks the EXACT substring the user specified.
# ---------------------------------------------------------------------------

# Maps each category id to the exact substring(s) that must appear
# in the YAML source.section (or source_2.section / source_3.section
# for multi-source categories).  Order: (source_field, required_substring).
_REQUIRED_CITES: list[tuple[str, str, str]] = [
    # (cat_id, source_field, required_substring)
    ("pregnant", "source", "(9)(A)(ii)(IX)"),
    ("pregnant", "source", "139 Stat. 313"),
    # tribal_member: (aa)-(cc) subparagraphs
    ("tribal_member", "source", "(9)(A)(ii)(II)(aa)-(cc)"),
    ("tribal_member", "source", "139 Stat. 312"),
    ("caregiver_child_or_disabled", "source", "(9)(A)(ii)(III)"),
    ("caregiver_child_or_disabled", "source", "139 Stat. 312"),
    ("vet_total_disability", "source", "(9)(A)(ii)(IV)"),
    ("vet_total_disability", "source", "139 Stat. 312"),
    ("medically_frail", "source", "(9)(A)(ii)(V)"),
    ("medically_frail", "source", "139 Stat. 312"),
    # medically_frail CMS: 42 CFR 435.554(c)(5)
    ("medically_frail", "source", "42 CFR 435.554(c)(5)"),
    ("snap_work", "source", "(9)(A)(ii)(VI)(bb)"),
    ("snap_work", "source", "139 Stat. 312"),
    ("pa_ca_work", "source", "(9)(A)(ii)(VI)(aa)"),
    ("pa_ca_work", "source", "SSA section 407"),
    ("pa_ca_work", "source", "139 Stat. 312"),
    ("substance_treatment", "source", "(9)(A)(ii)(VII)"),
    ("substance_treatment", "source", "139 Stat. 313"),
    # inmate: current inmate § (VIII), 139 Stat. 312 (NOT 312-313); release § (3)(A)(ii)
    ("inmate_or_released", "source", "(9)(A)(ii)(VIII)"),
    ("inmate_or_released", "source", "139 Stat. 312"),
    ("inmate_or_released", "source", "(3)(A)(ii)"),
    ("inmate_or_released", "source", "139 Stat. 308"),
    ("under_19", "source", "(3)(A)(i)(II)(aa)"),
    ("under_19", "source", "139 Stat. 308"),
    ("medicare_a_or_b", "source", "(3)(A)(i)(II)(bb)"),
    ("medicare_a_or_b", "source", "139 Stat. 308"),
    # age_65_or_older: must cite (9)(A)(i)(II)(bb); must NOT cite (i)(II)(aa)
    ("age_65_or_older", "source", "(9)(A)(i)(II)(bb)"),
    ("age_65_or_older", "source", "139 Stat. 311"),
    # currently_in_foster_care: NY page only
    ("currently_in_foster_care", "source", "NY State of Health"),
    # aged_out_foster_under_26: (9)(A)(ii)(I) + SSA §1902(a)(10)(A)(i)(IX)
    ("aged_out_foster_under_26", "source", "(9)(A)(ii)(I)"),
    ("aged_out_foster_under_26", "source", "(a)(10)(A)(i)(IX)"),
    ("aged_out_foster_under_26", "source", "139 Stat. 312"),
]


def _all_source_text(cat: dict) -> str:
    """Concatenate all source section strings for a category."""
    parts = []
    for key in ("source", "source_2", "source_3"):
        if key in cat:
            parts.append(cat[key].get("section", ""))
    return " | ".join(parts)


class TestExactSourceCitations:
    """Every YAML source section must contain the exact statutory cites
    specified in the user requirements.  Parametrized over the table above."""

    @pytest.mark.parametrize("cat_id,src_field,expected", _REQUIRED_CITES)
    def test_section_contains_exact_cite(
        self, cat_id: str, src_field: str, expected: str
    ) -> None:
        categories, _, _ = _load_rules()
        cat = next(c for c in categories if c["id"] == cat_id)
        combined = _all_source_text(cat)
        assert expected in combined, (
            f"Category '{cat_id}': expected {expected!r} in source sections; "
            f"got: {combined!r}"
        )

    def test_age_65_source_does_not_cite_i_II_aa(self) -> None:
        """age_65_or_older must NOT cite (i)(II)(aa) — that belongs to under_19."""
        categories, _, _ = _load_rules()
        cat = next(c for c in categories if c["id"] == "age_65_or_older")
        combined = _all_source_text(cat)
        assert "(i)(II)(aa)" not in combined, (
            f"age_65_or_older must not cite (i)(II)(aa); got: {combined!r}"
        )

    def test_pa_ca_work_uses_ssa_section_not_via(self) -> None:
        """pa_ca_work source must say 'SSA section 407', not 'via SSA §407'."""
        categories, _, _ = _load_rules()
        cat = next(c for c in categories if c["id"] == "pa_ca_work")
        combined = _all_source_text(cat)
        assert "SSA section 407" in combined, (
            f"pa_ca_work must say 'SSA section 407'; got: {combined!r}"
        )
        assert "via SSA §407" not in combined, (
            f"pa_ca_work must not say 'via SSA §407'; got: {combined!r}"
        )

    def test_substance_treatment_cites_vii_not_x(self) -> None:
        """substance_treatment must cite (9)(A)(ii)(VII), never (9)(A)(ii)(X)."""
        categories, _, _ = _load_rules()
        cat = next(c for c in categories if c["id"] == "substance_treatment")
        combined = _all_source_text(cat)
        assert "(9)(A)(ii)(VII)" in combined, (
            f"substance_treatment must cite (9)(A)(ii)(VII); got: {combined!r}"
        )
        assert "(9)(A)(ii)(X)" not in combined, (
            f"substance_treatment must not cite (9)(A)(ii)(X); got: {combined!r}"
        )

    def test_inmate_source_cites_312_not_312_313(self) -> None:
        """inmate_or_released (VIII) cite must say 139 Stat. 312, not 312-313."""
        categories, _, _ = _load_rules()
        cat = next(c for c in categories if c["id"] == "inmate_or_released")
        combined = _all_source_text(cat)
        assert (
            "139 Stat. 312;" in combined
            or "139 Stat. 312\n" in combined
            or ("139 Stat. 312" in combined and "139 Stat. 312-313" not in combined)
        ), (
            "inmate_or_released must cite 139 Stat. 312 (not 312-313); "
            f"got: {combined!r}"
        )
        assert "312-313" not in combined, (
            f"inmate_or_released must not cite 139 Stat. 312-313; got: {combined!r}"
        )

    def test_tribal_member_cites_aa_through_cc(self) -> None:
        """tribal_member source section must include (aa)-(cc) subparagraphs."""
        categories, _, _ = _load_rules()
        cat = next(c for c in categories if c["id"] == "tribal_member")
        combined = _all_source_text(cat)
        assert "(aa)-(cc)" in combined, (
            f"tribal_member source must cite (aa)-(cc); got: {combined!r}"
        )

    def test_medically_frail_cites_cfr_435_554(self) -> None:
        """medically_frail must include CMS 42 CFR 435.554(c)(5) cite."""
        categories, _, _ = _load_rules()
        cat = next(c for c in categories if c["id"] == "medically_frail")
        combined = _all_source_text(cat)
        assert "42 CFR 435.554(c)(5)" in combined, (
            f"medically_frail must cite 42 CFR 435.554(c)(5); got: {combined!r}"
        )


class TestPregnantWording:
    def test_pregnant_question_covers_12_months(self) -> None:
        """pregnant question_en must say 'last 12 months'."""
        categories, _, _ = _load_rules()
        cat = next(c for c in categories if c["id"] == "pregnant")
        q = cat["question_en"].lower()
        assert "12 months" in q, "pregnant question_en must cover 'last 12 months'"


class TestCaregiverWording:
    def test_caregiver_question_says_under_14(self) -> None:
        """caregiver question_en must use NY wording 'under 14'."""
        categories, _, _ = _load_rules()
        cat = next(c for c in categories if c["id"] == "caregiver_child_or_disabled")
        q = cat["question_en"].lower()
        assert "under 14" in q, "caregiver question_en must use NY wording 'under 14'"


# ---------------------------------------------------------------------------
# what_to_bring content tests
# ---------------------------------------------------------------------------

_EXPECTED_WTB_EN = "Ask your county or a navigator what proof they need."
_EXPECTED_WTB_ES = (
    "Pregúntele a su condado o a un asistente de inscripción (navigator)\n"
    "qué documentos necesitan.\n"
)


class TestWhatToBringContent:
    """Every what_to_bring field must be exactly the generic sentence."""

    @pytest.mark.parametrize("cat_id", _ALL_IDS)
    def test_what_to_bring_en_is_generic(self, cat_id: str) -> None:
        """what_to_bring_en must be exactly the standard English sentence."""
        categories, _, _ = _load_rules()
        cat = next(c for c in categories if c["id"] == cat_id)
        actual = cat["what_to_bring_en"].strip()
        assert actual == _EXPECTED_WTB_EN.strip(), (
            f"what_to_bring_en for '{cat_id}' must be exactly "
            f"{_EXPECTED_WTB_EN!r}; got {actual!r}"
        )

    @pytest.mark.parametrize("cat_id", _ALL_IDS)
    def test_what_to_bring_es_is_generic(self, cat_id: str) -> None:
        """what_to_bring_es must be exactly the standard Spanish sentence."""
        categories, _, _ = _load_rules()
        cat = next(c for c in categories if c["id"] == cat_id)
        actual = cat["what_to_bring_es"].strip()
        expected = (
            "Pregúntele a su condado o a un asistente de inscripción (navigator) "
            "qué documentos necesitan."
        )
        assert actual == expected, (
            f"what_to_bring_es for '{cat_id}' must be exactly "
            f"{expected!r}; got {actual!r}"
        )


# ---------------------------------------------------------------------------
# YAML quality tests: no forbidden strings, no em dashes
# ---------------------------------------------------------------------------

_USER_FACING_FIELDS = (
    "question_en",
    "question_es",
    "explanation_en",
    "explanation_es",
    "what_to_bring_en",
    "what_to_bring_es",
)


def _all_user_facing_text(categories: list[dict]) -> str:
    """Concatenate all user-facing string fields across all categories."""
    parts = []
    for cat in categories:
        for field in _USER_FACING_FIELDS:
            parts.append(cat.get(field, ""))
    return "\n".join(parts)


class TestYamlQuality:
    """The YAML must not contain forbidden strings or em dashes."""

    def test_no_100_percent_in_yaml(self) -> None:
        """'100%' must not appear anywhere in the YAML (vet is 'rated as total')."""
        categories, note_en, note_es = _load_rules()
        combined = _all_user_facing_text(categories) + note_en + note_es
        assert "100%" not in combined, "YAML must not contain '100%'"

    def test_no_cdib_in_yaml(self) -> None:
        """'CDIB' must not appear in what_to_bring fields."""
        categories, note_en, note_es = _load_rules()
        combined = _all_user_facing_text(categories) + note_en + note_es
        assert "CDIB" not in combined, "YAML must not contain 'CDIB'"

    def test_no_typically_accepted_in_yaml(self) -> None:
        """'typically accepted' must not appear in what_to_bring fields."""
        categories, note_en, note_es = _load_rules()
        combined = _all_user_facing_text(categories) + note_en + note_es
        assert "typically accepted" not in combined, (
            "YAML must not contain 'typically accepted'"
        )

    def test_no_typically_required_in_yaml(self) -> None:
        """'typically required' must not appear in what_to_bring fields."""
        categories, note_en, note_es = _load_rules()
        combined = _all_user_facing_text(categories) + note_en + note_es
        assert "typically required" not in combined, (
            "YAML must not contain 'typically required'"
        )

    def test_no_em_dash_in_user_facing_fields(self) -> None:
        """Em dash (U+2014) must not appear in any user-facing YAML string."""
        categories, note_en, note_es = _load_rules()
        combined = _all_user_facing_text(categories) + note_en + note_es
        assert "\u2014" not in combined, (
            "User-facing YAML strings must not contain an em dash (—)"
        )

    def test_no_em_dash_in_not_exempt_notes(self) -> None:
        """Em dash must not appear in not_exempt_note_en or not_exempt_note_es."""
        _, note_en, note_es = _load_rules()
        assert "\u2014" not in note_en, "not_exempt_note_en must not contain an em dash"
        assert "\u2014" not in note_es, "not_exempt_note_es must not contain an em dash"


# ---------------------------------------------------------------------------
# API integration tests  (FastAPI TestClient — no live I/O)
# ---------------------------------------------------------------------------


@pytest.fixture()
def client():
    from src.main import app

    return TestClient(app, raise_server_exceptions=True)


def _mock_generate_text(text: str):
    from src.llm.client import GenerateResult

    return patch(
        "src.main.generate", return_value=GenerateResult(text=text, backup_mode=False)
    )


def _mock_guardian_ground_pass():
    from src.llm.guardian import GuardianResult

    return patch(
        "src.main.check_groundedness",
        return_value=GuardianResult(passed=True, skipped=False),
    )


def _mock_guardian_ground_fail():
    from src.llm.guardian import GuardianResult

    return patch(
        "src.main.check_groundedness",
        return_value=GuardianResult(passed=False, skipped=False, risk_level="high"),
    )


class TestExemptQuestionsEndpoint:
    def test_returns_questions_list(self, client) -> None:
        resp = client.get("/api/exempt-questions")
        assert resp.status_code == 200
        data = resp.json()
        assert "questions" in data
        assert len(data["questions"]) > 0

    def test_returns_all_14_categories(self, client) -> None:
        resp = client.get("/api/exempt-questions")
        ids = {q["id"] for q in resp.json()["questions"]}
        assert ids == set(_ALL_IDS), (
            f"Expected all 14 category ids; missing: {set(_ALL_IDS) - ids}"
        )

    def test_questions_have_en_and_es(self, client) -> None:
        resp = client.get("/api/exempt-questions")
        for q in resp.json()["questions"]:
            assert q.get("id"), "question missing id"
            assert q.get("question_en"), f"question {q['id']} missing question_en"
            assert q.get("question_es"), f"question {q['id']} missing question_es"


class TestCheckExemptEndpoint:
    def test_exempt_result_shape(self, client) -> None:
        """Exempt answers → response includes required fields."""
        with (
            _mock_generate_text("You are exempt because you are pregnant."),
            _mock_guardian_ground_pass(),
        ):
            resp = client.post(
                "/api/check-exempt",
                json={"answers": {"pregnant": "yes"}, "lang": "en"},
            )

        assert resp.status_code == 200
        body = resp.json()
        assert body["exempt"] is True
        assert "pregnant" in body["matched_category_ids"]
        assert "explanation" in body
        assert "disclaimer" in body
        assert "phone" in body
        assert body["phone"] == "1-855-355-5777"

    def test_not_exempt_result_shape(self, client) -> None:
        """All-no answers → not exempt with correct fields."""
        with (
            _mock_generate_text("You do not qualify for an exemption."),
            _mock_guardian_ground_pass(),
        ):
            resp = client.post(
                "/api/check-exempt",
                json={"answers": {cid: "no" for cid in _ALL_IDS}, "lang": "en"},
            )

        assert resp.status_code == 200
        body = resp.json()
        assert body["exempt"] is False
        assert body["matched_category_ids"] == []

    def test_not_exempt_carries_educational_note(self, client) -> None:
        """not_exempt response must include the sourced educational-program note."""
        with (
            _mock_generate_text("You do not qualify."),
            _mock_guardian_ground_pass(),
        ):
            resp = client.post(
                "/api/check-exempt",
                json={"answers": {cid: "no" for cid in _ALL_IDS}, "lang": "en"},
            )

        body = resp.json()
        assert body["exempt"] is False
        # not_exempt_note must be present and cite §1902(xx)(2)(D)
        assert "not_exempt_note" in body
        assert "§1902(xx)(2)(D)" in body["not_exempt_note"]

    def test_not_exempt_note_not_present_when_exempt(self, client) -> None:
        """When exempt, not_exempt_note must be empty."""
        with (
            _mock_generate_text("You are exempt."),
            _mock_guardian_ground_pass(),
        ):
            resp = client.post(
                "/api/check-exempt",
                json={"answers": {"pregnant": "yes"}, "lang": "en"},
            )

        body = resp.json()
        assert body["exempt"] is True
        assert body.get("not_exempt_note", "") == ""

    def test_not_sure_recorded_in_response(self, client) -> None:
        """'not_sure' answers appear in not_sure_ids in the response."""
        with (
            _mock_generate_text("Please ask a navigator about your situation."),
            _mock_guardian_ground_pass(),
        ):
            resp = client.post(
                "/api/check-exempt",
                json={"answers": {"medically_frail": "not_sure"}, "lang": "en"},
            )

        body = resp.json()
        assert "medically_frail" in body["not_sure_ids"]

    def test_spanish_response_has_es_disclaimer(self, client) -> None:
        """When lang=es, the disclaimer is in Spanish."""
        with (
            _mock_generate_text("Está exenta/o del requisito de trabajo."),
            _mock_guardian_ground_pass(),
        ):
            resp = client.post(
                "/api/check-exempt",
                json={"answers": {"pregnant": "yes"}, "lang": "es"},
            )

        body = resp.json()
        # Spanish disclaimer must contain "asistente de inscripción"
        assert "asistente de inscripción" in body["disclaimer"]

    def test_ai_cannot_change_not_exempt_to_exempt(self, client) -> None:
        """If Guardian fails groundedness, the YAML text is used — not the AI rewrite.

        This verifies that even if the AI returns something that sounds like
        an exemption, the YAML-sourced fallback is used when Guardian catches it,
        and the engine result remains not_exempt.
        """
        # AI tries to claim exemption even though engine says not_exempt
        sneaky_ai_text = "Great news! You actually qualify for an exemption after all."
        with (
            _mock_generate_text(sneaky_ai_text),
            _mock_guardian_ground_fail(),
        ):
            resp = client.post(
                "/api/check-exempt",
                json={"answers": {cid: "no" for cid in _ALL_IDS}, "lang": "en"},
            )

        body = resp.json()
        # The engine result is authoritative: not exempt
        assert body["exempt"] is False
        # Guardian fallback was used
        assert body["guardian_fallback_used"] is True
        # The sneaky AI text must NOT appear
        assert "Great news" not in body["explanation"]
        assert "qualify for an exemption after all" not in body["explanation"]

    def test_guardian_fallback_uses_yaml_text_not_ai(self, client) -> None:
        """When Guardian groundedness fails on an exempt result, the YAML
        explanation is returned instead of the AI text."""
        sneaky_ai_text = "Actually you are NOT exempt despite what the rules say."
        with (
            _mock_generate_text(sneaky_ai_text),
            _mock_guardian_ground_fail(),
        ):
            resp = client.post(
                "/api/check-exempt",
                json={"answers": {"pregnant": "yes"}, "lang": "en"},
            )

        body = resp.json()
        assert body["exempt"] is True
        assert body["guardian_fallback_used"] is True
        assert "Actually you are NOT exempt" not in body["explanation"]

    def test_snap_work_yes_is_exempt_via_api(self, client) -> None:
        """snap_work=yes → exempt=True in the API response."""
        with (
            _mock_generate_text("You are exempt because of SNAP."),
            _mock_guardian_ground_pass(),
        ):
            resp = client.post(
                "/api/check-exempt",
                json={"answers": {"snap_work": "yes"}, "lang": "en"},
            )

        body = resp.json()
        assert body["exempt"] is True
        assert "snap_work" in body["matched_category_ids"]

    def test_inmate_released_yes_is_exempt_via_api(self, client) -> None:
        """inmate_or_released=yes → exempt=True in the API response."""
        with (
            _mock_generate_text("You are exempt because of incarceration status."),
            _mock_guardian_ground_pass(),
        ):
            resp = client.post(
                "/api/check-exempt",
                json={"answers": {"inmate_or_released": "yes"}, "lang": "en"},
            )

        body = resp.json()
        assert body["exempt"] is True
        assert "inmate_or_released" in body["matched_category_ids"]
