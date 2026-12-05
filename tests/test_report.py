"""Reporte exportable (Markdown): contenido y alcance metodologico."""

from backend.analysis.schema import PaperAnalysis, StatedLimitation
from backend.api.report import build_markdown_report
from backend.gaps.schema import CandidateGap, GapEvidence, ResolutionEvidence
from backend.models import GraphEdge, OpenAccessInfo, Paper, PaperGraph


def _graph():
    papers = [
        Paper(uid="p_a", title="Paper A", year=2022, citation_count=10,
              open_access=OpenAccessInfo(is_oa=True)),
        Paper(uid="p_b", title="Paper B", year=2023, citation_count=3,
              open_access=OpenAccessInfo(is_oa=False)),
    ]
    return PaperGraph(
        papers=papers,
        edges=[GraphEdge(source="p_a", target="p_b", kind="citation")],
        clusters={"p_a": 0, "p_b": 0},
    )


def _gap():
    return CandidateGap(
        gap_id="gap_1", run_id="run_1", cluster_id=0,
        title="Robustness to occlusion",
        description="Recurrent limitation across the cluster.",
        evidence=[GapEvidence(uid="p_a", quote="fails under heavy occlusion", grounded=True)],
        status="unresolved_in_corpus",
        resolution=[],
        support_count=2,
        caveats=["Evidence limited to the analyzed corpus."],
    )


def test_report_includes_scope_note_and_gap_content():
    graph = _graph()
    gap = _gap()
    analyses = [PaperAnalysis(
        uid="p_a", model="fake-model",
        limitations=[StatedLimitation(summary="s", source_quote="q", verified=True)],
        verification_rate=1.0,
    )]

    md = build_markdown_report("run_1", "occlusion robustness", graph, analyses, [gap])

    assert "Gap status reflects only the corpus analyzed" in md
    assert "Robustness to occlusion" in md
    assert "UNRESOLVED IN CORPUS" in md
    assert "fails under heavy occlusion" in md
    assert "Paper A" in md and "Paper B" in md      # tabla de corpus
    assert "1 with an open-access PDF (50%" in md    # solo p_a es OA


def test_report_handles_empty_gaps_and_analyses():
    graph = _graph()
    md = build_markdown_report("run_1", "topic", graph, [], [])
    assert "No candidate gaps have been detected" in md
    assert "Paper A" in md


def test_report_resolution_and_status_label():
    graph = _graph()
    gap = _gap()
    gap.status = "possibly_addressed"
    gap.resolution = [ResolutionEvidence(uid="p_b", rationale="Addresses occlusion.", grounded=True)]

    md = build_markdown_report("run_1", "topic", graph, [], [gap])

    assert "POSSIBLY ADDRESSED" in md
    assert "Possible resolvers" in md
    assert "Addresses occlusion." in md
