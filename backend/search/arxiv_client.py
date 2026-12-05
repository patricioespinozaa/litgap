"""Cliente de la API de arXiv.

Rol dentro de la capa 1: Fuente garantizada de PDFs de acceso abierto
para preprints. Tambien util para completar abstracts cuando otras
fuentes no los tienen.
Docs: https://info.arxiv.org/help/api/user-manual.html
"""

from __future__ import annotations

import logging
import xml.etree.ElementTree as ET

from backend.models import Author, OpenAccessInfo, Paper
from backend.search.http import RateLimitedClient

logger = logging.getLogger(__name__)

BASE = "http://export.arxiv.org/api/query"
NS = {"atom": "http://www.w3.org/2005/Atom"}


class ArxivClient:
    def __init__(self):
        self.http = RateLimitedClient()

    def search(self, topic: str, limit: int = 50) -> list[Paper]:
        params = {
            "search_query": f"all:{topic}",
            "start": 0,
            "max_results": min(limit, 100),
            "sortBy": "relevance",
        }
        resp = self.http.get(BASE, params=params)
        resp.raise_for_status()
        return self._parse_feed(resp.text)

    def _parse_feed(self, xml_text: str) -> list[Paper]:
        root = ET.fromstring(xml_text)
        papers = []
        for entry in root.findall("atom:entry", NS):
            arxiv_url = entry.findtext("atom:id", default="", namespaces=NS)
            arxiv_id = arxiv_url.split("/abs/")[-1] if "/abs/" in arxiv_url else None
            if not arxiv_id:
                continue
            published = entry.findtext("atom:published", default="", namespaces=NS)
            year = int(published[:4]) if len(published) >= 4 else None
            pdf_url = None
            for link in entry.findall("atom:link", NS):
                if link.get("title") == "pdf" or link.get("type") == "application/pdf":
                    pdf_url = link.get("href")
            papers.append(
                Paper(
                    uid="",
                    title=" ".join(
                        (entry.findtext("atom:title", default="", namespaces=NS)).split()
                    ),
                    abstract=" ".join(
                        (entry.findtext("atom:summary", default="", namespaces=NS)).split()
                    )
                    or None,
                    year=year,
                    arxiv_id=arxiv_id,
                    authors=[
                        Author(name=a.findtext("atom:name", default="", namespaces=NS))
                        for a in entry.findall("atom:author", NS)
                    ],
                    open_access=OpenAccessInfo(
                        is_oa=True,
                        pdf_url=pdf_url or f"https://arxiv.org/pdf/{arxiv_id}",
                        source="arxiv",
                    ),
                )
            )
        return papers
