"""Cliente de la Graph API de Semantic Scholar.

Puntos clave:
- Pedimos el campo "embedding" para reutilizar los vectores SPECTER v2 que
  Semantic Scholar ya computo (ahorra computo local en la capa 4).
- Pedimos "tldr" como resumen corto gratuito.
- "references" da el grafo de citacion saliente por paper.
Docs: https://api.semanticscholar.org/api-docs/graph
"""

from __future__ import annotations

import logging

from backend.config import settings
from backend.models import Author, OpenAccessInfo, Paper
from backend.search.http import RateLimitedClient

logger = logging.getLogger(__name__)

BASE = "https://api.semanticscholar.org/graph/v1"

SEARCH_FIELDS = ",".join(
    [
        "title",
        "abstract",
        "year",
        "venue",
        "authors",
        "externalIds",
        "citationCount",
        "isOpenAccess",
        "openAccessPdf",
        "tldr",
        "embedding.specter_v2",
    ]
)

REFS_FIELDS = "externalIds,paperId"


class SemanticScholarClient:
    def __init__(self):
        headers = {}
        if settings.s2_api_key:
            headers["x-api-key"] = settings.s2_api_key
        else:
            logger.warning(
                "Sin LITGAP_S2_API_KEY: Se usara el pool compartido de "
                "Semantic Scholar, que es lento. Pide una key gratuita."
            )
        self.http = RateLimitedClient(headers)

    def search(self, topic: str, limit: int = 50, year_from: int | None = None,
               year_to: int | None = None) -> list[Paper]:
        params: dict = {"query": topic, "limit": min(limit, 100), "fields": SEARCH_FIELDS}
        if year_from or year_to:
            params["year"] = f"{year_from or ''}-{year_to or ''}"
        resp = self.http.get(f"{BASE}/paper/search", params=params)
        resp.raise_for_status()
        data = resp.json().get("data") or []
        return [self._to_paper(item) for item in data]

    def fetch_references(self, s2_id: str) -> list[str]:
        """Devuelve IDs externos (DOI o s2_id) de los trabajos citados."""
        resp = self.http.get(
            f"{BASE}/paper/{s2_id}/references",
            params={"fields": REFS_FIELDS, "limit": 500},
        )
        if resp.status_code == 404:
            return []
        resp.raise_for_status()
        refs = []
        for item in resp.json().get("data") or []:
            cited = item.get("citedPaper") or {}
            ext = cited.get("externalIds") or {}
            refs.append(ext.get("DOI") or cited.get("paperId") or "")
        return [r for r in refs if r]

    @staticmethod
    def _to_paper(item: dict) -> Paper:
        ext = item.get("externalIds") or {}
        oa_pdf = (item.get("openAccessPdf") or {}).get("url")
        embedding = (item.get("embedding") or {}).get("vector")
        tldr = (item.get("tldr") or {}).get("text")
        return Paper(
            uid="",  # lo asigna el aggregator
            title=item.get("title") or "",
            abstract=item.get("abstract"),
            year=item.get("year"),
            venue=item.get("venue"),
            authors=[
                Author(name=a.get("name", ""), s2_id=a.get("authorId"))
                for a in item.get("authors") or []
            ],
            doi=ext.get("DOI"),
            arxiv_id=ext.get("ArXiv"),
            s2_id=item.get("paperId"),
            citation_count=item.get("citationCount"),
            open_access=OpenAccessInfo(
                is_oa=bool(item.get("isOpenAccess")),
                pdf_url=oa_pdf,
                source="s2" if oa_pdf else None,
            ),
            specter_embedding=embedding,
            tldr=tldr,
        )
