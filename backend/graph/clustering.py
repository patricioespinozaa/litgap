"""Capa 4b: Clustering tematico de papers.

Dos metodos configurables via LITGAP_CLUSTERING_METHOD:

- "kmeans_auto" (default): KMeans con seleccion automatica de k por
  silhouette score. Solo depende de scikit-learn, es determinista con
  seed fija, y funciona bien con corpus de 30-500 papers.
- "hdbscan": UMAP + HDBSCAN, el clasico para clustering de embeddings de
  documentos. Detecta clusteres de densidad variable y marca ruido (-1),
  pero agrega dos dependencias pesadas y es sensible a hiperparametros
  con corpus chicos. Instalar con: pip install "litgap[hdbscan]".

Los clusteres alimentan directamente la capa 5 (v2): Cada cluster define
el ambito dentro del cual se agregan limitaciones para sintetizar vacios.
"""

from __future__ import annotations

import logging

import numpy as np

from backend.config import settings

logger = logging.getLogger(__name__)

RANDOM_STATE = 42


def cluster_embeddings(embeddings: np.ndarray) -> np.ndarray:
    n = embeddings.shape[0]
    if n < 5:
        return np.zeros(n, dtype=int)
    if settings.clustering_method == "hdbscan":
        return _hdbscan(embeddings)
    return _kmeans_auto(embeddings)


def _kmeans_auto(embeddings: np.ndarray) -> np.ndarray:
    from sklearn.cluster import KMeans
    from sklearn.metrics import silhouette_score

    n = embeddings.shape[0]
    k_max = max(2, min(12, n // 5))
    best_labels, best_score = None, -1.0
    for k in range(2, k_max + 1):
        km = KMeans(n_clusters=k, random_state=RANDOM_STATE, n_init="auto")
        labels = km.fit_predict(embeddings)
        score = silhouette_score(embeddings, labels, metric="cosine")
        if score > best_score:
            best_labels, best_score = labels, score
    logger.info("KMeans auto: k=%d (silhouette=%.3f)", len(set(best_labels)), best_score)
    return best_labels


def _hdbscan(embeddings: np.ndarray) -> np.ndarray:
    import umap
    import hdbscan

    reduced = umap.UMAP(
        n_neighbors=15, n_components=5, metric="cosine", random_state=RANDOM_STATE
    ).fit_transform(embeddings)
    clusterer = hdbscan.HDBSCAN(min_cluster_size=max(3, embeddings.shape[0] // 20))
    labels = clusterer.fit_predict(reduced)
    logger.info(
        "HDBSCAN: %d clusteres, %d puntos de ruido",
        len(set(labels)) - (1 if -1 in labels else 0),
        int((labels == -1).sum()),
    )
    return labels
