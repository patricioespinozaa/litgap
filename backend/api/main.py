"""API HTTP para el frontend (v0).

Endpoints:
- POST /runs                       Busca + construye el grafo (job en background).
- POST /runs/{run_id}/analyze      Capa 3: extraccion por paper (job en background).
- GET  /runs/{run_id}/analyze/estimate  Costo estimado de la capa 3, sin gastar nada.
- POST /runs/{run_id}/gaps         Capa 5: sintesis de vacios (job en background).
- POST /runs/{run_id}/expand       Amplia el corpus de una corrida existente (job en background).
- POST /runs/{run_id}/papers/upload  Sube un PDF propio y lo agrega al corpus (job en background).
- GET  /runs/jobs/{job_id}         Estado/progreso de cualquiera de los jobs de arriba.
- POST /runs/jobs/{job_id}/cancel  Pide cancelar un job en curso (cooperativo, entre etapas).
- POST /search/quick               Busqueda liviana sin persistir (para "verificar en la literatura").
- GET  /runs                       Lista corridas guardadas.
- GET  /runs/{run_id}              Devuelve el grafo de una corrida.
- GET  /runs/{run_id}/analyses     Extracciones de capa 3 de una corrida.
- GET  /runs/{run_id}/gaps         Vacios candidatos de una corrida.
- GET  /runs/{run_id}/report       Reporte exportable en Markdown (vacios + estadisticas del corpus).

Todo trabajo pesado corre en un hilo aparte (helper _start_job); el
cliente hace polling de /runs/jobs/{job_id} para ver la etapa actual,
cancelar, y leer el resultado final.

Arrancar con: uvicorn backend.api.main:app --reload
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend.config import settings
from backend.graph.builder import build_graph
from backend.ingest.downloader import download_open_access_pdfs
from backend.ingest.extractor import extract_all
from backend.models import OpenAccessInfo, Paper, SearchQuery
from backend.search.aggregator import SearchAggregator
from backend.storage import db

logging.basicConfig(
    level=settings.log_level,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)

app = FastAPI(title="litgap", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://localhost:3000"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# --- Runner generico de jobs en background ---

class CancelledError(Exception):
    pass


_jobs_lock = threading.Lock()
_jobs: dict[str, dict] = {}


def _set_job(job_id: str, **fields) -> None:
    with _jobs_lock:
        _jobs[job_id].update(fields)


def _check_cancelled(job_id: str) -> None:
    with _jobs_lock:
        if _jobs[job_id]["cancel_requested"]:
            raise CancelledError


def _start_job(target, *args, **meta) -> str:
    job_id = f"job_{uuid.uuid4().hex[:10]}"
    with _jobs_lock:
        _jobs[job_id] = {
            "status": "pending",
            "stage": "en cola",
            "created_at": time.time(),
            "cancel_requested": False,
            "run_id": None,
            "result": None,
            "error": None,
            **meta,
        }
    threading.Thread(target=_job_wrapper, args=(job_id, target, args), daemon=True).start()
    return job_id


def _job_wrapper(job_id: str, target, args: tuple) -> None:
    try:
        _set_job(job_id, status="running")
        target(job_id, *args)
    except CancelledError:
        logger.info("Job %s cancelado por el usuario", job_id)
        _set_job(job_id, status="cancelled", stage="cancelado")
    except HTTPException as exc:
        _set_job(job_id, status="error", stage="error", error=exc.detail)
    except Exception as exc:
        logger.exception("Job %s fallo", job_id)
        _set_job(job_id, status="error", stage="error", error=str(exc))


@app.get("/runs/jobs/{job_id}")
def get_job(job_id: str) -> dict:
    with _jobs_lock:
        job = _jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Job no encontrado")
        return {k: v for k, v in job.items() if k != "cancel_requested"}


@app.post("/runs/jobs/{job_id}/cancel")
def cancel_job(job_id: str) -> dict:
    with _jobs_lock:
        job = _jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Job no encontrado")
        if job["status"] in ("done", "error", "cancelled"):
            return {"job_id": job_id, "status": job["status"]}
        job["cancel_requested"] = True
    return {"job_id": job_id, "status": "cancelling"}


# --- Capa 1+2+4: Crear una corrida ---

def _job_create_run(job_id: str, query: SearchQuery) -> None:
    _set_job(job_id, stage="buscando papers (S2, OpenAlex, arXiv)")
    aggregator = SearchAggregator()
    papers = aggregator.run(query)
    if not papers:
        raise HTTPException(status_code=404, detail="La busqueda no devolvio papers")
    _check_cancelled(job_id)

    _set_job(job_id, stage=f"enriqueciendo referencias ({len(papers)} papers)")
    aggregator.enrich_references(papers)
    _check_cancelled(job_id)

    _set_job(job_id, stage="descargando PDFs de acceso abierto")
    download_open_access_pdfs(papers)
    _check_cancelled(job_id)

    _set_job(job_id, stage="extrayendo texto y secciones")
    extract_all(papers)
    _check_cancelled(job_id)

    _set_job(job_id, stage="construyendo grafo (embeddings + clustering)")
    graph = build_graph(papers)
    _check_cancelled(job_id)

    run_id = db.save_run(query.topic, graph)
    _set_job(
        job_id,
        status="done",
        stage="listo",
        run_id=run_id,
        result={
            "run_id": run_id,
            "papers": len(graph.papers),
            "edges": len(graph.edges),
            "clusters": len(set(graph.clusters.values())),
        },
    )


@app.post("/runs", status_code=202)
def create_run(query: SearchQuery) -> dict:
    job_id = _start_job(_job_create_run, query, topic=query.topic)
    return {"job_id": job_id, "status": "pending"}


@app.get("/runs")
def get_runs() -> list[dict]:
    return db.list_runs()


@app.get("/runs/{run_id}")
def get_run(run_id: str) -> dict:
    graph = db.load_run(run_id)
    if graph is None:
        raise HTTPException(status_code=404, detail="Corrida no encontrada")
    return graph.model_dump()


# --- Capa 3: Analisis LLM ---

def _job_analyze(job_id: str, run_id: str, max_papers: int | None) -> None:
    from backend.analysis.extractor import analyze_corpus

    graph = db.load_run(run_id)
    if graph is None:
        raise HTTPException(status_code=404, detail="Corrida no encontrada")

    total = min(max_papers, len(graph.papers)) if max_papers else len(graph.papers)
    _set_job(job_id, stage=f"analizando 0/{total} papers")

    def on_progress(i: int, n: int) -> None:
        _set_job(job_id, stage=f"analizando {i}/{n} papers")
        _check_cancelled(job_id)

    results = analyze_corpus(graph.papers, max_papers=max_papers, on_progress=on_progress)
    _set_job(
        job_id,
        status="done",
        stage="listo",
        run_id=run_id,
        result={
            "run_id": run_id,
            "analyzed": len(results),
            "with_limitations": sum(1 for r in results if r.limitations),
            "mean_verification_rate": (
                round(sum(r.verification_rate for r in results) / len(results), 3)
                if results else None
            ),
        },
    )


@app.post("/runs/{run_id}/analyze", status_code=202)
def analyze_run(run_id: str, max_papers: int | None = None) -> dict:
    """Capa 3: Extraccion estructurada por paper. Correr primero
    GET /runs/{run_id}/analyze/estimate para conocer el costo aproximado."""
    job_id = _start_job(_job_analyze, run_id, max_papers, run_id=run_id)
    return {"job_id": job_id, "status": "pending"}


@app.get("/runs/{run_id}/analyze/estimate")
def estimate_analyze(run_id: str, max_papers: int | None = None) -> dict:
    from backend.analysis.extractor import estimate_analysis

    graph = db.load_run(run_id)
    if graph is None:
        raise HTTPException(status_code=404, detail="Corrida no encontrada")
    try:
        return estimate_analysis(graph.papers, max_papers=max_papers)
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/runs/{run_id}/analyses")
def get_analyses(run_id: str) -> list[dict]:
    graph = db.load_run(run_id)
    if graph is None:
        raise HTTPException(status_code=404, detail="Corrida no encontrada")
    analyses = db.load_analyses_for_uids([p.uid for p in graph.papers])
    return [a.model_dump() for a in analyses]


# --- Capa 5: Deteccion de vacios ---

def _job_gaps(job_id: str, run_id: str) -> None:
    from backend.gaps.synthesizer import synthesize_gaps

    graph = db.load_run(run_id)
    if graph is None:
        raise HTTPException(status_code=404, detail="Corrida no encontrada")

    def on_progress(cluster_id: int, cluster_size: int) -> None:
        _set_job(job_id, stage=f"sintetizando vacios: cluster {cluster_id} ({cluster_size} papers)")
        _check_cancelled(job_id)

    try:
        gaps = synthesize_gaps(run_id, graph, on_progress=on_progress)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc))

    _set_job(
        job_id,
        status="done",
        stage="listo",
        run_id=run_id,
        result={
            "run_id": run_id,
            "gaps": len(gaps),
            "unresolved_in_corpus": sum(
                1 for g in gaps if g.status == "unresolved_in_corpus"
            ),
            "possibly_addressed": sum(1 for g in gaps if g.status == "possibly_addressed"),
        },
    )


@app.post("/runs/{run_id}/gaps", status_code=202)
def synthesize_run_gaps(run_id: str) -> dict:
    """Capa 5: Sintesis de vacios por cluster. Requiere capa 3 ejecutada."""
    job_id = _start_job(_job_gaps, run_id, run_id=run_id)
    return {"job_id": job_id, "status": "pending"}


@app.get("/runs/{run_id}/gaps")
def get_gaps(run_id: str) -> list[dict]:
    return [g.model_dump() for g in db.load_gaps(run_id)]


# --- Reporte exportable (Markdown) ---

@app.get("/runs/{run_id}/report")
def get_report(run_id: str) -> Response:
    """Reporte narrativo en Markdown: vacios detectados con su evidencia y
    caveats, mas estadisticas del corpus. Pensado para pegar en un borrador
    o compartir con un coautor; no es un formato de import estructurado
    (BibTeX/RIS queda para una version futura, ver docs/product-audit.md)."""
    from backend.api.report import build_markdown_report

    graph = db.load_run(run_id)
    if graph is None:
        raise HTTPException(status_code=404, detail="Corrida no encontrada")
    run_meta = next((r for r in db.list_runs() if r["run_id"] == run_id), None)
    topic = run_meta["topic"] if run_meta else run_id
    analyses = db.load_analyses_for_uids([p.uid for p in graph.papers])
    gaps = db.load_gaps(run_id)

    markdown = build_markdown_report(run_id, topic, graph, analyses, gaps)
    return Response(
        content=markdown,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="litgap-report-{run_id}.md"'},
    )


# --- Verificacion externa y ampliacion de corpus ---

class ExpandRequest(BaseModel):
    # Una de las dos vias: una busqueda nueva por tema, o papers ya
    # traidos por /search/quick que el usuario decidio incorporar.
    topic: str | None = None
    limit: int = 30
    year_from: int | None = None
    year_to: int | None = None
    open_access_only: bool = False
    external_papers: list[dict] | None = None


@app.post("/search/quick")
def quick_search(query: SearchQuery) -> list[dict]:
    """Busqueda liviana sin persistir: sin descarga de PDF, extraccion ni
    embeddings. Pensada para chequear si ya existe literatura sobre un
    vacio candidato, sin pagar el costo de una corrida completa."""
    papers = SearchAggregator().run(query)
    return [p.model_dump() for p in papers]


def _job_expand(job_id: str, run_id: str, req: ExpandRequest) -> None:
    graph = db.load_run(run_id)
    if graph is None:
        raise HTTPException(status_code=404, detail="Corrida no encontrada")
    _check_cancelled(job_id)

    aggregator = SearchAggregator()
    if req.external_papers:
        new_papers = [Paper(**p) for p in req.external_papers]
        _set_job(job_id, stage=f"agregando {len(new_papers)} papers seleccionados")
    elif req.topic:
        _set_job(job_id, stage=f"buscando papers para ampliar ('{req.topic}')")
        new_papers = aggregator.run(SearchQuery(
            topic=req.topic, limit=req.limit, year_from=req.year_from,
            year_to=req.year_to, open_access_only=req.open_access_only,
        ))
    else:
        raise HTTPException(status_code=400, detail="Se requiere 'topic' o 'external_papers'")

    if not new_papers:
        raise HTTPException(status_code=404, detail="No se encontraron papers nuevos para agregar")
    _check_cancelled(job_id)

    before = len(graph.papers)
    # Los papers existentes van primero para que conserven su uid al fusionar.
    merged = aggregator._dedupe(graph.papers + new_papers)
    added = len(merged) - before

    _set_job(job_id, stage=f"enriqueciendo referencias ({len(merged)} papers en total)")
    aggregator.enrich_references(merged)
    _check_cancelled(job_id)

    # Idempotentes: los papers ya descargados/extraidos se saltan (chequeo por archivo en disco).
    _set_job(job_id, stage="descargando PDFs de acceso abierto")
    download_open_access_pdfs(merged)
    _check_cancelled(job_id)

    _set_job(job_id, stage="extrayendo texto y secciones")
    extract_all(merged)
    _check_cancelled(job_id)

    _set_job(job_id, stage="reconstruyendo grafo (embeddings + clustering)")
    new_graph = build_graph(merged)
    _check_cancelled(job_id)

    db.update_run(run_id, new_graph)
    _set_job(
        job_id,
        status="done",
        stage="listo",
        run_id=run_id,
        result={
            "run_id": run_id,
            "papers": len(new_graph.papers),
            "added": added,
            "edges": len(new_graph.edges),
            "clusters": len(set(new_graph.clusters.values())),
        },
    )


@app.post("/runs/{run_id}/expand", status_code=202)
def expand_run(run_id: str, req: ExpandRequest) -> dict:
    job_id = _start_job(_job_expand, run_id, req, run_id=run_id)
    return {"job_id": job_id, "status": "pending"}


# --- Subida manual de un PDF propio ---

def _job_upload_paper(job_id: str, run_id: str, paper: Paper) -> None:
    graph = db.load_run(run_id)
    if graph is None:
        raise HTTPException(status_code=404, detail="Corrida no encontrada")
    _check_cancelled(job_id)

    _set_job(job_id, stage="extrayendo texto del PDF subido")
    extract_all([paper])
    _check_cancelled(job_id)

    aggregator = SearchAggregator()
    before = len(graph.papers)
    # Mismo camino que "Expand corpus": el paper subido se fusiona por
    # DOI/arXiv/titulo si ya existia en el corpus (ej. lo habiamos
    # encontrado sin PDF abierto), o se agrega como nuevo.
    merged = aggregator._dedupe(graph.papers + [paper])
    added = len(merged) - before

    _set_job(job_id, stage=f"reconstruyendo grafo ({len(merged)} papers en total)")
    new_graph = build_graph(merged)
    _check_cancelled(job_id)

    db.update_run(run_id, new_graph)
    _set_job(
        job_id,
        status="done",
        stage="listo",
        run_id=run_id,
        result={
            "run_id": run_id,
            "papers": len(new_graph.papers),
            "added": added,
            "edges": len(new_graph.edges),
            "clusters": len(set(new_graph.clusters.values())),
        },
    )


@app.post("/runs/{run_id}/papers/upload", status_code=202)
async def upload_paper(
    run_id: str,
    file: UploadFile = File(...),
    title: str = Form(...),
    year: int | None = Form(None),
    venue: str | None = Form(None),
    doi: str | None = Form(None),
    arxiv_id: str | None = Form(None),
) -> dict:
    """Agrega al corpus un PDF al que el usuario tiene acceso legitimo (ej.
    institucional, no necesariamente de acceso abierto publico). Es la
    excepcion deliberada a la politica de "acceso abierto estricto" de la
    capa 2 (ver docs/design-decisions.md); por eso se marca
    open_access.is_oa=False y source="manual", para que el frontend y el
    reporte exportable puedan distinguir este paper de uno descubierto por
    una fuente abierta."""
    graph = db.load_run(run_id)
    if graph is None:
        raise HTTPException(status_code=404, detail="Corrida no encontrada")
    if not title.strip():
        raise HTTPException(status_code=400, detail="El titulo es obligatorio")

    filename = (file.filename or "").lower()
    if not filename.endswith(".pdf") and file.content_type != "application/pdf":
        raise HTTPException(status_code=400, detail="El archivo debe ser un PDF")

    uid = f"p_{uuid.uuid4().hex[:10]}"
    settings.pdf_dir.mkdir(parents=True, exist_ok=True)
    dest = settings.pdf_dir / f"{uid}.pdf"
    limit = settings.max_pdf_mb * 1024 * 1024
    size = 0
    try:
        with open(dest, "wb") as f:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > limit:
                    raise HTTPException(
                        status_code=400,
                        detail=f"El PDF supera el limite de {settings.max_pdf_mb} MB",
                    )
                f.write(chunk)
    except HTTPException:
        dest.unlink(missing_ok=True)
        raise
    if size == 0:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="El archivo esta vacio")

    paper = Paper(
        uid=uid,
        title=title.strip(),
        year=year,
        venue=venue or None,
        doi=doi or None,
        arxiv_id=arxiv_id or None,
        open_access=OpenAccessInfo(is_oa=False, source="manual"),
        pdf_path=str(dest),
    )

    job_id = _start_job(_job_upload_paper, run_id, paper, run_id=run_id)
    return {"job_id": job_id, "status": "pending"}


# El frontend estatico se monta al final: Las rutas de API declaradas
# arriba tienen prioridad, y todo lo demas (/, /app.js, /styles.css) lo
# sirve StaticFiles. Sin build chain: Ver docs/design-decisions.md.
_FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"
if _FRONTEND_DIR.is_dir():
    app.mount("/", StaticFiles(directory=_FRONTEND_DIR, html=True), name="frontend")
