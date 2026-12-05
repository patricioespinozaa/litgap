"""Verificacion de citas contra el texto fuente (capa 3)."""

from backend.analysis.verify import quote_in_text

SOURCE = ("Our approach has limi-\ntations. The model fails on cluttered "
          "scenes with heavy occlusion.")


def test_exact_quote_verifies():
    assert quote_in_text(
        "The model fails on cluttered scenes with heavy occlusion", SOURCE)


def test_hyphenated_linebreak_tolerated():
    assert quote_in_text("Our approach has limitations. The model fails", SOURCE)


def test_invented_quote_rejected():
    assert not quote_in_text(
        "We cannot handle multilingual documents in the current version", SOURCE)


def test_too_short_quote_rejected():
    assert not quote_in_text("The model", SOURCE)
