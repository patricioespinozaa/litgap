"""Flujo de la capa 3: Extraccion, verificacion y cache."""

import json
import pathlib

import pytest

from backend.analysis import extractor
from backend.config import settings
from backend.models import Paper
from tests.conftest import FakeBackend

SOURCE = "The model fails on cluttered scenes with heavy occlusion."

VALID_RESPONSE = json.dumps({
    "research_question": "Q", "method": "M", "contribution": "C",
    "datasets": ["D1"],
    "limitations": [
        {"summary": "Fails under occlusion",
         "source_quote": "The model fails on cluttered scenes with heavy occlusion",
         "section": "limitations"},
        {"summary": "Invented",
         "source_quote": "This quote does not exist anywhere in the source text",
         "section": None},
    ],
    "future_work": [],
})


@pytest.fixture
def paper(isolated_data_dir):
    p = Paper(uid="p_test", title="T", abstract="A")
    text_file = isolated_data_dir / "p_test.json"
    text_file.write_text(json.dumps(
        {"full_text": SOURCE, "sections": {"limitations": SOURCE}}))
    p.text_path = str(text_file)
    return p


def test_verification_marks_real_and_invented_quotes(paper):
    result = extractor.analyze_paper(paper, FakeBackend([VALID_RESPONSE]))
    assert [l.verified for l in result.limitations] == [True, False]
    assert result.verification_rate == 0.5
    assert result.input_kind == "sections"


def test_cache_avoids_second_llm_call(paper):
    extractor.analyze_paper(paper, FakeBackend([VALID_RESPONSE]))
    exploding = FakeBackend([])  # cualquier llamada haria IndexError
    cached = extractor.analyze_paper(paper, exploding)
    assert cached.limitations[0].summary == "Fails under occlusion"
    assert exploding.calls == []


def test_invalid_json_yields_empty_analysis(paper):
    result = extractor.analyze_paper(paper, FakeBackend(["not json at all {"]))
    assert result.limitations == []


def test_abstract_only_fallback(isolated_data_dir):
    p = Paper(uid="p_nofull", title="T", abstract="Only abstract")
    result = extractor.analyze_paper(
        p, FakeBackend([json.dumps({"limitations": [], "future_work": []})]))
    assert result.input_kind == "abstract_only"
