"""Capa 3: Orquestacion de la extraccion estructurada por paper.

Flujo por paper:
1. Cargar secciones extraidas en la capa 2 (si existen).
2. Armar input con presupuesto de secciones (prompts.build_input_text).
3. Consultar cache en SQLite por (uid, modelo): Si existe, no se paga
   de nuevo.
4. Llamar al backend LLM configurado, parsear JSON tolerante y validar
   contra el esquema Pydantic.
5. Verificar cada source_quote contra el texto fuente y calcular la
   tasa de verificacion del paper.
6. Persistir en SQLite.

analyze_corpus() ademas imprime una estimacion de costo ANTES de llamar
a la API y respeta max_papers como freno de mano.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Callable

from backend.analysis.llm_client import (
    estimate_cost_usd,
    estimate_tokens,
    get_backend,
)
from backend.analysis.prompts import (
    SYSTEM_PROMPT,
    build_input_text,
    build_user_prompt,
    parse_model_json,
)
from backend.analysis.schema import PaperAnalysis
from backend.analysis.verify import quote_in_text
from backend.config import settings
from backend.models import Paper
from backend.storage import db

logger = logging.getLogger(__name__)


def _load_sections(paper: Paper) -> tuple[dict[str, str] | None, str]:
    """Devuelve (secciones, texto_fuente_para_verificacion)."""
    if paper.text_path and Path(paper.text_path).exists():
        doc = json.loads(Path(paper.text_path).read_text(encoding="utf-8"))
        source = doc.get("full_text") or ""
        return doc.get("sections") or None, source
    return None, f"{paper.title}\n{paper.abstract or ''}\n{paper.tldr or ''}"


def analyze_paper(paper: Paper, backend=None) -> PaperAnalysis:
    backend = backend or get_backend()
    cached = db.load_analysis(paper.uid, backend.model_name)
    if cached is not None:
        return cached

    sections, source_text = _load_sections(paper)
    input_text, input_kind = build_input_text(paper, sections)
    user_prompt = build_user_prompt(paper, input_text, input_kind)

    raw = backend.complete(SYSTEM_PROMPT, user_prompt)
    try:
        data = parse_model_json(raw)
    except json.JSONDecodeError:
        logger.error("JSON invalido para %s; se guarda extraccion vacia", paper.uid)
        data = {}

    analysis = PaperAnalysis(
        uid=paper.uid,
        research_question=data.get("research_question"),
        method=data.get("method"),
        contribution=data.get("contribution"),
        datasets=[d for d in data.get("datasets") or [] if isinstance(d, str)],
        limitations=[
            item for item in data.get("limitations") or []
            if isinstance(item, dict) and item.get("summary") and item.get("source_quote")
        ],
        future_work=[
            item for item in data.get("future_work") or []
            if isinstance(item, dict) and item.get("summary") and item.get("source_quote")
        ],
        model=backend.model_name,
        input_kind=input_kind,
        input_tokens_est=estimate_tokens(user_prompt),
    )

    _verify_quotes(analysis, source_text)
    db.save_analysis(analysis)
    return analysis


def _verify_quotes(analysis: PaperAnalysis, source_text: str) -> None:
    total = verified = 0
    for item in list(analysis.limitations) + list(analysis.future_work):
        total += 1
        item.verified = quote_in_text(item.source_quote, source_text)
        if item.verified:
            verified += 1
    analysis.verification_rate = (verified / total) if total else 1.0
    if total and analysis.verification_rate < 0.5:
        logger.warning(
            "Paper %s: Solo %d/%d citas verificadas; extraccion poco confiable",
            analysis.uid, verified, total,
        )


def estimate_analysis(papers: list[Paper], max_papers: int | None = None) -> dict:
    """Estimacion de costo previa, sin llamar al LLM. Lanza RuntimeError si
    el backend configurado no tiene lo que necesita (ej. falta API key)."""
    backend = get_backend()
    targets = papers[: max_papers or len(papers)]
    est_input = 0
    for paper in targets:
        sections, _ = _load_sections(paper)
        input_text, kind = build_input_text(paper, sections)
        est_input += estimate_tokens(build_user_prompt(paper, input_text, kind))
    est_output = len(targets) * settings.llm_max_output_tokens // 2
    cost = estimate_cost_usd(est_input, est_output)
    return {
        "papers": len(targets),
        "input_tokens_est": est_input,
        "cost_usd_est": round(cost, 4),
        "backend": settings.llm_backend,
        "model": backend.model_name,
    }


def analyze_corpus(
    papers: list[Paper],
    max_papers: int | None = None,
    dry_run: bool = False,
    on_progress: Callable[[int, int], None] | None = None,
) -> list[PaperAnalysis]:
    estimate = estimate_analysis(papers, max_papers)
    logger.info(
        "Estimacion: %d papers, ~%d tokens de entrada, costo aprox %.4f USD "
        "(backend=%s, modelo=%s)",
        estimate["papers"], estimate["input_tokens_est"], estimate["cost_usd_est"],
        estimate["backend"], estimate["model"],
    )
    if dry_run:
        return []

    backend = get_backend()
    targets = papers[: max_papers or len(papers)]
    results = []
    for i, paper in enumerate(targets, 1):
        try:
            analysis = analyze_paper(paper, backend)
            results.append(analysis)
            logger.info(
                "[%d/%d] %s: %d limitaciones (%.0f%% verificadas)",
                i, len(targets), paper.uid, len(analysis.limitations),
                analysis.verification_rate * 100,
            )
        except Exception:
            logger.exception("Fallo el analisis de %s; se continua", paper.uid)
        if on_progress:
            on_progress(i, len(targets))
    return results
