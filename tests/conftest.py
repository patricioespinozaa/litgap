"""Fixtures compartidas: Directorio de datos temporal por test."""

import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from backend.config import settings


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    yield tmp_path


class FakeBackend:
    """Backend LLM determinista para tests: Devuelve lo que se le programe."""

    model_name = "fake-model"

    def __init__(self, responses):
        # responses: Lista de strings o callables(system, user) -> string.
        self._responses = list(responses)
        self.calls = []

    def complete(self, system, user):
        self.calls.append((system, user))
        item = self._responses.pop(0)
        return item(system, user) if callable(item) else item
