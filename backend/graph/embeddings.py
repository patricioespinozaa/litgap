"""Capa 4a: Embeddings por paper.

Estrategia de dos niveles pensada para el hardware objetivo (RTX 3050 6GB,
o directamente CPU):

1. Reutilizar el embedding SPECTER v2 que Semantic Scholar ya computo y
   entrega gratis via API (paper.specter_embedding). Costo local: Cero.
2. Para papers sin embedding de S2, computar localmente con un modelo
   pequeno (BAAI/bge-small-en-v1.5, ~130 MB) sobre titulo + abstract.

Importante: SPECTER v2 (768 dims) y bge-small (384 dims) viven en espacios
distintos y NO son comparables entre si. Por eso la politica es todo-o-nada
por corrida: Si algun paper del corpus no tiene embedding de S2, se
recomputa TODO el corpus con el modelo local para que el clustering sea
coherente. Con corpus de 50-500 papers esto toma segundos incluso en CPU.
"""

from __future__ import annotations

import logging

import numpy as np

from backend.config import settings
from backend.models import Paper

logger = logging.getLogger(__name__)


def embed_corpus(papers: list[Paper]) -> np.ndarray:
    with_s2 = sum(1 for p in papers if p.specter_embedding)
    if with_s2 == len(papers) and papers:
        logger.info("Usando %d embeddings SPECTER v2 de Semantic Scholar", with_s2)
        return np.array([p.specter_embedding for p in papers], dtype=np.float32)

    logger.info(
        "Solo %d/%d papers traen embedding de S2: Se recomputa todo localmente "
        "con %s para mantener un espacio vectorial coherente",
        with_s2, len(papers), settings.embedding_model,
    )
    return _embed_local(papers)


def _embed_local(papers: list[Paper]) -> np.ndarray:
    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer(settings.embedding_model)
    texts = [
        f"{p.title}. {p.abstract or p.tldr or ''}".strip()
        for p in papers
    ]
    return model.encode(
        texts, normalize_embeddings=True, show_progress_bar=True, batch_size=32
    ).astype(np.float32)


def cosine_similarity_matrix(embeddings: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(embeddings, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    normalized = embeddings / norms
    return normalized @ normalized.T
