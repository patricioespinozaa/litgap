"""Modelos de datos centrales, compartidos por todas las capas.

Un Paper se identifica canonicamente por su DOI cuando existe; si no,
por su arXiv ID; si no, por el ID del proveedor que lo encontro.
La deduplicacion entre fuentes (Semantic Scholar / OpenAlex / arXiv)
se hace en search/aggregator.py usando esta jerarquia de IDs.
"""

from __future__ import annotations

from typing import Optional
from pydantic import BaseModel, Field


class Author(BaseModel):
    name: str
    # IDs por proveedor, cuando esten disponibles.
    s2_id: Optional[str] = None
    openalex_id: Optional[str] = None


class OpenAccessInfo(BaseModel):
    is_oa: bool = False
    # URL directa al PDF de acceso abierto (nunca contenido de paywall).
    pdf_url: Optional[str] = None
    # Licencia declarada (ej. cc-by), util para decidir redistribucion.
    license: Optional[str] = None
    # Fuente de la que salio el enlace: "arxiv" | "openalex" | "s2" | "pmc"
    source: Optional[str] = None


class Paper(BaseModel):
    """Registro canonico de un paper tras deduplicacion."""

    # ID interno estable dentro de una corrida (se asigna en el aggregator).
    uid: str

    title: str
    abstract: Optional[str] = None
    year: Optional[int] = None
    venue: Optional[str] = None
    authors: list[Author] = Field(default_factory=list)

    doi: Optional[str] = None
    arxiv_id: Optional[str] = None
    s2_id: Optional[str] = None
    openalex_id: Optional[str] = None

    citation_count: Optional[int] = None
    # UIDs / IDs externos de trabajos citados por este paper.
    # Se normalizan a uids internos al construir el grafo.
    referenced_ids: list[str] = Field(default_factory=list)

    open_access: OpenAccessInfo = Field(default_factory=OpenAccessInfo)

    # Embedding precomputado por Semantic Scholar (SPECTER v2), si esta disponible.
    # Evita computar embeddings propios para la mayoria de los papers.
    specter_embedding: Optional[list[float]] = None

    # TLDR generado por Semantic Scholar, util como resumen corto gratuito.
    tldr: Optional[str] = None

    # Ruta local del PDF descargado y del texto extraido (capa 2).
    pdf_path: Optional[str] = None
    text_path: Optional[str] = None


class SearchQuery(BaseModel):
    """Input de la capa 1."""

    topic: str
    seed_paper: Optional[str] = None  # DOI o arXiv ID opcional
    limit: int = 50
    year_from: Optional[int] = None
    year_to: Optional[int] = None
    open_access_only: bool = False


class GraphEdge(BaseModel):
    source: str  # uid
    target: str  # uid
    kind: str  # "citation" | "similarity"
    weight: float = 1.0


class PaperGraph(BaseModel):
    """Output serializable de la capa 4, consumible por el frontend."""

    papers: list[Paper]
    edges: list[GraphEdge]
    # uid -> etiqueta de cluster (-1 significa ruido / sin cluster).
    clusters: dict[str, int] = Field(default_factory=dict)
