"""Fusion y deduplicacion de resultados de las tres fuentes.

Estrategia de deduplicacion (en orden de confianza):
1. DOI normalizado.
2. arXiv ID (sin sufijo de version).
3. Titulo normalizado (minusculas, sin puntuacion) + anio.

Cuando dos registros son el mismo paper, se fusionan campo a campo
prefiriendo el valor no nulo; los IDs de proveedor se acumulan para
poder cruzar el grafo de citacion despues.
"""

from __future__ import annotations

import logging
import re
import uuid

from backend.models import Paper, SearchQuery
from backend.search.arxiv_client import ArxivClient
from backend.search.openalex import OpenAlexClient
from backend.search.semantic_scholar import SemanticScholarClient

logger = logging.getLogger(__name__)


def _norm_doi(doi: str | None) -> str | None:
    if not doi:
        return None
    return doi.lower().strip().removeprefix("https://doi.org/")


def _norm_arxiv(arxiv_id: str | None) -> str | None:
    if not arxiv_id:
        return None
    return re.sub(r"v\d+$", "", arxiv_id.strip().lower())


def _norm_title(title: str, year: int | None) -> str:
    t = re.sub(r"[^a-z0-9 ]", "", title.lower())
    t = re.sub(r"\s+", " ", t).strip()
    return f"{t}::{year or ''}"


def _merge(base: Paper, other: Paper) -> Paper:
    data = base.model_dump()
    for field, value in other.model_dump().items():
        if data.get(field) in (None, "", [], {}):
            data[field] = value
    # open_access: Preferir la entrada que tenga pdf_url.
    if not base.open_access.pdf_url and other.open_access.pdf_url:
        data["open_access"] = other.open_access.model_dump()
    # referenced_ids: Union de ambas listas.
    data["referenced_ids"] = list(set(base.referenced_ids) | set(other.referenced_ids))
    return Paper(**data)


class SearchAggregator:
    def __init__(self):
        self.s2 = SemanticScholarClient()
        self.openalex = OpenAlexClient()
        self.arxiv = ArxivClient()

    def run(self, query: SearchQuery) -> list[Paper]:
        results: list[Paper] = []
        for name, fn in [
            ("semantic_scholar", lambda: self.s2.search(
                query.topic, query.limit, query.year_from, query.year_to)),
            ("openalex", lambda: self.openalex.search(
                query.topic, query.limit, query.year_from, query.year_to,
                query.open_access_only)),
            ("arxiv", lambda: self.arxiv.search(query.topic, query.limit)),
        ]:
            try:
                found = fn()
                logger.info("%s: %d resultados", name, len(found))
                results.extend(found)
            except Exception:
                logger.exception("Fallo la fuente %s; se continua con las demas", name)

        deduped = self._dedupe(results)
        if query.open_access_only:
            deduped = [p for p in deduped if p.open_access.is_oa]
        logger.info("Total tras deduplicar: %d papers", len(deduped))
        return deduped

    def _dedupe(self, papers: list[Paper]) -> list[Paper]:
        by_key: dict[str, Paper] = {}
        canonical_of: dict[str, str] = {}  # cualquier clave -> clave canonica

        for paper in papers:
            keys = [
                k for k in (
                    _norm_doi(paper.doi),
                    _norm_arxiv(paper.arxiv_id),
                    _norm_title(paper.title, paper.year) if paper.title else None,
                )
                if k
            ]
            existing = next((canonical_of[k] for k in keys if k in canonical_of), None)
            if existing:
                by_key[existing] = _merge(by_key[existing], paper)
                canon = existing
            else:
                canon = keys[0] if keys else str(uuid.uuid4())
                paper.uid = f"p_{uuid.uuid4().hex[:10]}"
                by_key[canon] = paper
            for k in keys:
                canonical_of[k] = canon
        return list(by_key.values())

    def enrich_references(self, papers: list[Paper], max_papers: int = 100) -> None:
        """Completa referencias via Semantic Scholar para papers que no las
        tienen de OpenAlex. Un request por paper: Usar con moderacion."""
        pending = [p for p in papers if not p.referenced_ids and p.s2_id][:max_papers]
        for paper in pending:
            try:
                paper.referenced_ids = self.s2.fetch_references(paper.s2_id)
            except Exception:
                logger.exception("No se pudieron traer referencias de %s", paper.uid)
