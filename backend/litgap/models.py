"""Modelos de datos centrales.

Un Paper unificado independiente de la fuente (Semantic Scholar, OpenAlex, arXiv).
La clave canonica de deduplicacion es, en orden de preferencia: DOI normalizado,
arXiv ID, o hash del titulo normalizado.
"""

from __future__ import annotations

import hashlib
import re
from typing import Optional

from pydantic import BaseModel, Field


def normalize_doi(doi: Optional[str]) -> Optional[str]:
    if not doi:
        return None
    doi = doi.strip().lower()
    doi = re.sub(r"^https?://(dx\.)?doi\.org/", "", doi)
    return doi or None


def normalize_title(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()


class Paper(BaseModel):
    # Identificadores
    doi: Optional[str] = None
    arxiv_id: Optional[str] = None
    s2_id: Optional[str] = None          # Semantic Scholar paperId
    openalex_id: Optional[str] = None    # Ej. "W2741809807"

    # Metadata
    title: str
    abstract: Optional[str] = None
    authors: list[str] = Field(default_factory=list)
    year: Optional[int] = None
    venue: Optional[str] = None
    citation_count: Optional[int] = None

    # Acceso abierto
    is_open_access: bool = False
    oa_pdf_url: Optional[str] = None

    # Grafo: IDs canonicos de los papers que este paper referencia
    references: list[str] = Field(default_factory=list)

    # Embedding (SPECTER2 de Semantic Scholar si esta disponible; si no, local)
    embedding: Optional[list[float]] = None
    embedding_source: Optional[str] = None  # "specter2_api" | "local_bge_small"

    # Ingesta
    pdf_path: Optional[str] = None
    fulltext_path: Optional[str] = None

    @property
    def canonical_id(self) -> str:
        """ID estable para deduplicar y para los nodos del grafo."""
        doi = normalize_doi(self.doi)
        if doi:
            return f"doi:{doi}"
        if self.arxiv_id:
            return f"arxiv:{self.arxiv_id}"
        h = hashlib.sha1(normalize_title(self.title).encode()).hexdigest()[:16]
        return f"title:{h}"


class CitationEdge(BaseModel):
    source: str  # canonical_id del paper que cita
    target: str  # canonical_id del paper citado
    kind: str = "citation"  # "citation" | "similarity"
    weight: float = 1.0


class GraphExport(BaseModel):
    """Formato de salida compatible con react-force-graph ({nodes, links})."""
    nodes: list[dict]
    links: list[dict]
    clusters: dict[str, list[str]] = Field(default_factory=dict)
