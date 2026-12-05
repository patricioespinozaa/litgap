"""Heuristica de secciones (capa 2)."""

from backend.ingest.extractor import _split_sections


def test_numbered_headings_detected():
    text = ("Preamble\n1. Introduction\nintro body\n"
            "6 Limitations\nour method fails on X\n7. Conclusion\nbye")
    sections = _split_sections(text)
    assert "fails on X" in sections["limitations"]
    assert "intro body" in sections["introduction"]


def test_threats_to_validity_maps_to_limitations():
    text = "Threats to Validity\nexternal validity is limited"
    assert "limitations" in _split_sections(text)


def test_no_headings_yields_empty():
    assert _split_sections("just a wall of text with no headings") == {}
