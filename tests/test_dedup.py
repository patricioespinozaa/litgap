"""Deduplicacion entre fuentes (capa 1)."""

from backend.models import Paper
from backend.search.aggregator import SearchAggregator, _norm_arxiv, _norm_doi


def test_doi_normalization():
    assert _norm_doi("https://doi.org/10.1234/ABC") == "10.1234/abc"
    assert _norm_doi(None) is None


def test_arxiv_version_stripped():
    assert _norm_arxiv("2507.02694v2") == "2507.02694"


def test_same_paper_from_two_sources_is_merged():
    agg = SearchAggregator.__new__(SearchAggregator)  # sin clientes reales
    from_s2 = Paper(uid="", title="A Great Paper", year=2024,
                    doi="10.1/x", abstract=None)
    from_oa = Paper(uid="", title="A Great Paper", year=2024,
                    doi="https://doi.org/10.1/X", abstract="the abstract",
                    referenced_ids=["W123"])
    merged = agg._dedupe([from_s2, from_oa])
    assert len(merged) == 1
    assert merged[0].abstract == "the abstract"
    assert merged[0].referenced_ids == ["W123"]


def test_different_papers_stay_separate():
    agg = SearchAggregator.__new__(SearchAggregator)
    a = Paper(uid="", title="Paper One", year=2024, doi="10.1/a")
    b = Paper(uid="", title="Paper Two", year=2024, doi="10.1/b")
    assert len(agg._dedupe([a, b])) == 2
