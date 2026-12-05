"""Capa 4c: Construccion del grafo de papers.

Aristas de dos tipos:
- "citation": Citacion real dentro del corpus. Se resuelven los
  referenced_ids (DOIs, IDs de OpenAlex, s2_ids) contra los papers del
  corpus; las referencias a papers fuera del corpus se descartan (v0).
- "similarity": k vecinos mas cercanos por coseno sobre los embeddings,
  filtrados por umbral. Complementa la citacion, que suele ser rala en
  corpus chicos o muy recientes (los preprints casi no tienen citas aun).
"""

from __future__ import annotations

import logging

import numpy as np

from backend.config import settings
from backend.graph.clustering import cluster_embeddings
from backend.graph.embeddings import cosine_similarity_matrix, embed_corpus
from backend.models import GraphEdge, Paper, PaperGraph

logger = logging.getLogger(__name__)


def build_graph(papers: list[Paper]) -> PaperGraph:
    citation_edges = _citation_edges(papers)
    embeddings = embed_corpus(papers)
    similarity_edges = _similarity_edges(papers, embeddings)
    labels = cluster_embeddings(embeddings)
    clusters = {p.uid: int(labels[i]) for i, p in enumerate(papers)}
    logger.info(
        "Grafo: %d nodos, %d aristas de citacion, %d de similitud",
        len(papers), len(citation_edges), len(similarity_edges),
    )
    return PaperGraph(
        papers=papers,
        edges=citation_edges + similarity_edges,
        clusters=clusters,
    )


def _citation_edges(papers: list[Paper]) -> list[GraphEdge]:
    # Indice: Cualquier ID conocido -> uid interno.
    index: dict[str, str] = {}
    for p in papers:
        for key in (p.doi, p.arxiv_id, p.s2_id, p.openalex_id):
            if key:
                index[key.lower()] = p.uid

    edges = []
    for p in papers:
        for ref in p.referenced_ids:
            target = index.get(ref.lower())
            if target and target != p.uid:
                edges.append(GraphEdge(source=p.uid, target=target, kind="citation"))
    # Deduplicar pares.
    seen = set()
    unique = []
    for e in edges:
        key = (e.source, e.target)
        if key not in seen:
            seen.add(key)
            unique.append(e)
    return unique


def _similarity_edges(papers: list[Paper], embeddings: np.ndarray) -> list[GraphEdge]:
    if len(papers) < 2:
        return []
    sim = cosine_similarity_matrix(embeddings)
    np.fill_diagonal(sim, -1.0)
    edges = []
    seen: set[tuple[str, str]] = set()
    k = settings.similarity_top_k
    for i, p in enumerate(papers):
        neighbor_idx = np.argsort(sim[i])[::-1][:k]
        for j in neighbor_idx:
            score = float(sim[i, j])
            if score < settings.similarity_threshold:
                continue
            a, b = sorted((p.uid, papers[j].uid))
            if (a, b) in seen:
                continue
            seen.add((a, b))
            edges.append(GraphEdge(source=a, target=b, kind="similarity", weight=score))
    return edges
