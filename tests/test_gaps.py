"""Flujo de la capa 5: Anclaje, recurrencia, resolucion."""

import json

import pytest

from backend.analysis.schema import PaperAnalysis, StatedLimitation
from backend.gaps import synthesizer
from backend.models import GraphEdge, Paper, PaperGraph
from backend.storage import db
from tests.conftest import FakeBackend

QUOTES = {
    "p_a": "our model fails under heavy occlusion between objects",
    "p_b": "performance degrades significantly when objects are occluded",
    "p_c": "occlusion remains a major source of errors in our evaluation",
    "p_d": "we only evaluate on English-language documents",
}

STAGE_A = json.dumps({"gaps": [
    {"title": "Robustness to occlusion", "description": "Recurrent.",
     "evidence": [
         {"uid": "p_a", "quote": QUOTES["p_a"]},
         {"uid": "p_b", "quote": QUOTES["p_b"]},
         {"uid": "p_d", "quote": "invented quote for p_d"},
     ]},
    {"title": "Single-paper gap", "description": "No recurrence.",
     "evidence": [{"uid": "p_d", "quote": QUOTES["p_d"]}]},
]})

STAGE_B = json.dumps({"addressed": True, "resolution": [
    {"uid": "p_e", "rationale": "Occlusion-robust method."},
    {"uid": "p_external", "rationale": "Hallucinated external paper."},
]})


@pytest.fixture
def run(isolated_data_dir):
    papers = [Paper(uid=u, title=u.upper(), year=y) for u, y in
              [("p_a", 2022), ("p_b", 2022), ("p_c", 2023),
               ("p_d", 2023), ("p_e", 2024)]]
    graph = PaperGraph(
        papers=papers,
        edges=[GraphEdge(source="p_e", target="p_a", kind="citation")],
        clusters={p.uid: 0 for p in papers},
    )
    run_id = db.save_run("t", graph)
    for uid, quote in QUOTES.items():
        db.save_analysis(PaperAnalysis(
            uid=uid, model="fake-model",
            limitations=[StatedLimitation(
                summary="s", source_quote=quote, verified=True)]))
    db.save_analysis(PaperAnalysis(uid="p_e", model="fake-model",
                                   contribution="Occlusion-robust grounding"))
    return run_id, graph


def test_grounding_recurrence_and_resolution(run, monkeypatch):
    run_id, graph = run
    backend = FakeBackend([STAGE_A, STAGE_B])
    monkeypatch.setattr(synthesizer, "get_backend", lambda: backend)

    gaps = synthesizer.synthesize_gaps(run_id, graph)

    assert len(gaps) == 1                      # el de un solo paper se descarta
    gap = gaps[0]
    assert gap.support_count == 2              # evidencia inventada de p_d fuera
    assert all(ev.grounded for ev in gap.evidence)
    assert gap.status == "possibly_addressed"
    assert [r.uid for r in gap.resolution] == ["p_e"]  # externo descartado
    assert any("corpus analizado" in c for c in gap.caveats)
    assert len(db.load_gaps(run_id)) == 1      # persistido


def test_unverified_limitations_excluded_by_default(run, monkeypatch):
    run_id, graph = run
    db.save_analysis(PaperAnalysis(
        uid="p_a", model="fake-model",
        limitations=[StatedLimitation(
            summary="s", source_quote=QUOTES["p_a"], verified=False)]))

    def check_prompt(system, user):
        assert QUOTES["p_a"] not in user       # la no verificada no se entrega
        return json.dumps({"gaps": []})

    backend = FakeBackend([check_prompt])
    monkeypatch.setattr(synthesizer, "get_backend", lambda: backend)
    assert synthesizer.synthesize_gaps(run_id, graph) == []
