"""Capa 5: Orquestacion de la deteccion de vacios.

Flujo por cluster:
1. Reunir los analisis de capa 3 de los papers del cluster y filtrar su
   evidencia: Por defecto solo limitaciones/trabajo futuro con cita
   verificada (configurable con include_unverified, que las incluye pero
   deja constancia en los caveats del vacio).
2. Etapa A: Pedir al LLM los vacios recurrentes con evidencia por uid.
3. Anclaje programatico: Cada (uid, quote) devuelto debe corresponder a
   una limitacion realmente entregada. Evidencia sin anclar se descarta;
   vacios con soporte de menos de min_support papers distintos se
   descartan completos.
4. Etapa B: Construir el conjunto de posibles resolutores (papers que
   citan a la evidencia segun el grafo, o del mismo cluster y mas
   recientes) y preguntar si alguno declara abordar el vacio. Los uid
   devueltos se anclan contra el conjunto entregado.
5. Persistir en SQLite, asociado al run.
"""

from __future__ import annotations

import json
import logging
import uuid
from collections import defaultdict
from typing import Callable

from backend.analysis.llm_client import get_backend
from backend.analysis.prompts import parse_model_json
from backend.analysis.schema import PaperAnalysis
from backend.analysis.verify import normalize
from backend.config import settings
from backend.gaps.prompts import (
    STAGE_A_SYSTEM,
    STAGE_B_SYSTEM,
    build_stage_a_prompt,
    build_stage_b_prompt,
)
from backend.gaps.schema import CandidateGap, GapEvidence, ResolutionEvidence
from backend.models import Paper, PaperGraph
from backend.storage import db

logger = logging.getLogger(__name__)


def synthesize_gaps(
    run_id: str,
    graph: PaperGraph,
    on_progress: Callable[[int, int], None] | None = None,
) -> list[CandidateGap]:
    backend = get_backend()
    analyses = {
        a.uid: a for a in db.load_analyses_for_uids([p.uid for p in graph.papers])
    }
    if not analyses:
        raise RuntimeError(
            "No hay analisis de capa 3 para esta corrida: Ejecutar primero "
            "scripts/run_analysis.py"
        )

    papers_by_uid = {p.uid: p for p in graph.papers}
    clusters: dict[int, list[Paper]] = defaultdict(list)
    for paper in graph.papers:
        clusters[graph.clusters.get(paper.uid, -1)].append(paper)

    citing_of = _build_citing_index(graph)

    all_gaps: list[CandidateGap] = []
    for cluster_id, members in sorted(clusters.items()):
        if on_progress:
            on_progress(cluster_id, len(members))
        if cluster_id == -1 or len(members) < settings.gap_min_cluster_size:
            continue
        cluster_analyses = _filter_evidence(
            [analyses[p.uid] for p in members if p.uid in analyses]
        )
        with_evidence = [a for a in cluster_analyses if a.limitations or a.future_work]
        if len(with_evidence) < settings.gap_min_support:
            logger.info(
                "Cluster %d: Solo %d papers con evidencia, se omite",
                cluster_id, len(with_evidence),
            )
            continue

        gaps = _stage_a(run_id, cluster_id, members, with_evidence, backend)
        for gap in gaps:
            _stage_b(gap, members, papers_by_uid, analyses, citing_of, backend)
            _add_caveats(gap, analyses)
        all_gaps.extend(gaps)
        logger.info("Cluster %d: %d vacios candidatos", cluster_id, len(gaps))

    db.save_gaps(run_id, all_gaps)
    return all_gaps


def _filter_evidence(analyses: list[PaperAnalysis]) -> list[PaperAnalysis]:
    if settings.gap_include_unverified:
        return analyses
    filtered = []
    for a in analyses:
        clone = a.model_copy(deep=True)
        clone.limitations = [l for l in clone.limitations if l.verified]
        clone.future_work = [f for f in clone.future_work if f.verified]
        filtered.append(clone)
    return filtered


# --- Etapa A ---

def _stage_a(run_id, cluster_id, members, analyses, backend) -> list[CandidateGap]:
    prompt = build_stage_a_prompt(members, analyses)
    raw = backend.complete(STAGE_A_SYSTEM, prompt)
    try:
        data = parse_model_json(raw)
    except json.JSONDecodeError:
        logger.error("Etapa A: JSON invalido en cluster %d", cluster_id)
        return []

    # Indice de anclaje: uid -> set de citas normalizadas realmente entregadas.
    given: dict[str, set[str]] = defaultdict(set)
    for a in analyses:
        for item in list(a.limitations) + list(a.future_work):
            given[a.uid].add(normalize(item.source_quote))

    gaps = []
    for item in data.get("gaps") or []:
        if not isinstance(item, dict) or not item.get("title"):
            continue
        evidence = []
        for ev in item.get("evidence") or []:
            if not isinstance(ev, dict):
                continue
            uid, quote = ev.get("uid", ""), ev.get("quote", "")
            grounded = normalize(quote) in given.get(uid, set())
            if not grounded:
                logger.warning(
                    "Evidencia sin anclar descartada en '%s': uid=%s",
                    item["title"], uid,
                )
                continue
            evidence.append(GapEvidence(uid=uid, quote=quote, grounded=True))

        support = len({ev.uid for ev in evidence})
        if support < settings.gap_min_support:
            logger.info(
                "Vacio '%s' descartado: Soporte anclado de %d papers (< %d)",
                item["title"], support, settings.gap_min_support,
            )
            continue
        gaps.append(
            CandidateGap(
                gap_id=f"gap_{uuid.uuid4().hex[:10]}",
                run_id=run_id,
                cluster_id=cluster_id,
                title=item["title"],
                description=item.get("description", ""),
                evidence=evidence,
                support_count=support,
                model=backend.model_name,
            )
        )
    return gaps


# --- Etapa B ---

def _build_citing_index(graph: PaperGraph) -> dict[str, set[str]]:
    """uid citado -> conjunto de uids que lo citan (solo aristas de citacion)."""
    citing: dict[str, set[str]] = defaultdict(set)
    for edge in graph.edges:
        if edge.kind == "citation":
            citing[edge.target].add(edge.source)
    return citing


def _stage_b(gap, members, papers_by_uid, analyses, citing_of, backend) -> None:
    evidence_uids = {ev.uid for ev in gap.evidence}
    evidence_years = [
        papers_by_uid[u].year for u in evidence_uids
        if u in papers_by_uid and papers_by_uid[u].year
    ]
    min_year = min(evidence_years) if evidence_years else None

    candidates: dict[str, Paper] = {}
    # Papers del corpus que citan a la evidencia.
    for uid in evidence_uids:
        for citing_uid in citing_of.get(uid, ()):
            if citing_uid not in evidence_uids and citing_uid in papers_by_uid:
                candidates[citing_uid] = papers_by_uid[citing_uid]
    # Papers del mismo cluster mas recientes que la evidencia mas antigua.
    for paper in members:
        if paper.uid in evidence_uids:
            continue
        if min_year is None or (paper.year and paper.year >= min_year):
            candidates[paper.uid] = paper

    if not candidates:
        return

    prompt = build_stage_b_prompt(
        gap.title, gap.description, list(candidates.values()), analyses
    )
    raw = backend.complete(STAGE_B_SYSTEM, prompt)
    try:
        data = parse_model_json(raw)
    except json.JSONDecodeError:
        logger.error("Etapa B: JSON invalido para '%s'", gap.title)
        return

    resolution = []
    for item in data.get("resolution") or []:
        if not isinstance(item, dict):
            continue
        uid = item.get("uid", "")
        grounded = uid in candidates
        if not grounded:
            logger.warning(
                "Resolutor sin anclar descartado en '%s': uid=%s", gap.title, uid
            )
            continue
        resolution.append(
            ResolutionEvidence(
                uid=uid, rationale=item.get("rationale", ""), grounded=True
            )
        )
    if data.get("addressed") and resolution:
        gap.status = "possibly_addressed"
        gap.resolution = resolution


def _add_caveats(gap: CandidateGap, analyses: dict[str, PaperAnalysis]) -> None:
    abstract_only = [
        ev.uid for ev in gap.evidence
        if analyses.get(ev.uid) and analyses[ev.uid].input_kind == "abstract_only"
    ]
    if abstract_only:
        gap.caveats.append(
            f"Evidencia de {len(abstract_only)} paper(s) proviene solo del abstract "
            "(sin texto completo disponible)"
        )
    if settings.gap_include_unverified:
        gap.caveats.append(
            "Corrida con include_unverified: Puede incluir citas no verificadas "
            "contra el texto fuente"
        )
    gap.caveats.append(
        "Estado evaluado unicamente dentro del corpus analizado; pueden existir "
        "trabajos externos que aborden este vacio"
    )
