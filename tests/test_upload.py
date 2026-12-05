"""Subida manual de un PDF propio (decision de producto: permitir PDFs
no descubiertos por una fuente de acceso abierto, ver docs/product-audit.md
decision #2). extract_all y build_graph se sustituyen por dobles
deterministas: lo que se prueba aca es el endpoint (validacion, fusion en
el corpus, marcado como "manual"), no la extraccion de PDF real ni el
clustering, ya cubiertos por sus propios tests."""

import io
import time

from fastapi.testclient import TestClient

from backend.api import main as api_main
from backend.models import GraphEdge, Paper, PaperGraph
from backend.storage import db


def _make_run():
    papers = [Paper(uid="p_a", title="Existing paper", year=2022)]
    graph = PaperGraph(papers=papers, edges=[], clusters={"p_a": 0})
    return db.save_run("topic", graph)


def _wait_for_job(client, job_id, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = client.get(f"/runs/jobs/{job_id}").json()
        if job["status"] in ("done", "error", "cancelled"):
            return job
        time.sleep(0.02)
    raise TimeoutError("job did not finish in time")


def test_upload_paper_merges_into_corpus_as_manual(monkeypatch):
    run_id = _make_run()
    monkeypatch.setattr(api_main, "extract_all", lambda papers: None)

    def fake_build_graph(papers):
        return PaperGraph(
            papers=papers,
            edges=[GraphEdge(source="p_a", target=papers[-1].uid, kind="citation")],
            clusters={p.uid: 0 for p in papers},
        )

    monkeypatch.setattr(api_main, "build_graph", fake_build_graph)

    client = TestClient(api_main.app)
    resp = client.post(
        f"/runs/{run_id}/papers/upload",
        data={"title": "My own uploaded paper", "year": "2024"},
        files={"file": ("mine.pdf", io.BytesIO(b"%PDF-1.4 fake content"), "application/pdf")},
    )
    assert resp.status_code == 202
    job = _wait_for_job(client, resp.json()["job_id"])

    assert job["status"] == "done"
    assert job["result"]["added"] == 1
    assert job["result"]["papers"] == 2

    graph = db.load_run(run_id)
    uploaded = next(p for p in graph.papers if p.title == "My own uploaded paper")
    assert uploaded.open_access.is_oa is False       # no es "OA": subido a mano
    assert uploaded.open_access.source == "manual"
    assert uploaded.pdf_path is not None


def test_upload_rejects_non_pdf():
    run_id = _make_run()
    client = TestClient(api_main.app)
    resp = client.post(
        f"/runs/{run_id}/papers/upload",
        data={"title": "Not a pdf"},
        files={"file": ("mine.txt", io.BytesIO(b"hello"), "text/plain")},
    )
    assert resp.status_code == 400


def test_upload_requires_existing_run():
    client = TestClient(api_main.app)
    resp = client.post(
        "/runs/run_missing/papers/upload",
        data={"title": "x"},
        files={"file": ("mine.pdf", io.BytesIO(b"%PDF-1.4"), "application/pdf")},
    )
    assert resp.status_code == 404


def test_upload_requires_nonempty_title():
    run_id = _make_run()
    client = TestClient(api_main.app)
    resp = client.post(
        f"/runs/{run_id}/papers/upload",
        data={"title": "   "},
        files={"file": ("mine.pdf", io.BytesIO(b"%PDF-1.4"), "application/pdf")},
    )
    assert resp.status_code == 400
