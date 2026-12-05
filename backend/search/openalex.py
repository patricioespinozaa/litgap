"""Cliente de OpenAlex.

Rol dentro de la capa 1:
- Fuente principal del grafo de citacion: "referenced_works" viene incluido
  en cada resultado de busqueda, sin requests adicionales (ventaja grande
  sobre Semantic Scholar, que requiere un request extra por paper).
- Fuente confiable de URLs de acceso abierto via "best_oa_location".
Docs: https://docs.openalex.org
"""

from __future__ import annotations

import logging

from backend.config import settings
from backend.models import Author, OpenAccessInfo, Paper
from backend.search.http import RateLimitedClient

logger = logging.getLogger(__name__)

BASE = "https://api.openalex.org"


def _reconstruct_abstract(inverted_index: dict | None) -> str | None:
    """OpenAlex entrega el abstract como indice invertido; lo reconstruimos."""
    if not inverted_index:
        return None
    positions: list[tuple[int, str]] = []
    for word, idxs in inverted_index.items():
        for i in idxs:
            positions.append((i, word))
    positions.sort()
    return " ".join(word for _, word in positions)


class OpenAlexClient:
    def __init__(self):
        self.http = RateLimitedClient()
        self._mailto = settings.openalex_mailto

    def search(self, topic: str, limit: int = 50, year_from: int | None = None,
               year_to: int | None = None, oa_only: bool = False) -> list[Paper]:
        filters = ["type:article"]
        if year_from:
            filters.append(f"from_publication_date:{year_from}-01-01")
        if year_to:
            filters.append(f"to_publication_date:{year_to}-12-31")
        if oa_only:
            filters.append("is_oa:true")
        params = {
            "search": topic,
            "filter": ",".join(filters),
            "per-page": min(limit, 200),
            "select": ",".join(
                [
                    "id", "doi", "title", "publication_year", "authorships",
                    "abstract_inverted_index", "cited_by_count",
                    "referenced_works", "best_oa_location", "open_access",
                    "primary_location", "ids",
                ]
            ),
        }
        if self._mailto:
            params["mailto"] = self._mailto
        resp = self.http.get(f"{BASE}/works", params=params)
        resp.raise_for_status()
        return [self._to_paper(w) for w in resp.json().get("results") or []]

    @staticmethod
    def _to_paper(w: dict) -> Paper:
        best_oa = w.get("best_oa_location") or {}
        ids = w.get("ids") or {}
        doi = (w.get("doi") or "").replace("https://doi.org/", "") or None
        venue = ((w.get("primary_location") or {}).get("source") or {}).get("display_name")
        arxiv_id = None
        # OpenAlex expone arXiv como una landing page en algunos casos.
        landing = (best_oa.get("landing_page_url") or "")
        if "arxiv.org/abs/" in landing:
            arxiv_id = landing.split("arxiv.org/abs/")[-1]
        return Paper(
            uid="",
            title=w.get("title") or "",
            abstract=_reconstruct_abstract(w.get("abstract_inverted_index")),
            year=w.get("publication_year"),
            venue=venue,
            authors=[
                Author(
                    name=(a.get("author") or {}).get("display_name", ""),
                    openalex_id=(a.get("author") or {}).get("id"),
                )
                for a in w.get("authorships") or []
            ],
            doi=doi,
            arxiv_id=arxiv_id,
            openalex_id=w.get("id"),
            citation_count=w.get("cited_by_count"),
            referenced_ids=w.get("referenced_works") or [],
            open_access=OpenAccessInfo(
                is_oa=bool((w.get("open_access") or {}).get("is_oa")),
                pdf_url=best_oa.get("pdf_url"),
                license=best_oa.get("license"),
                source="openalex" if best_oa.get("pdf_url") else None,
            ),
        )
