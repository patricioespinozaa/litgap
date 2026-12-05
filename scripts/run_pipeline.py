"""CLI para correr el pipeline v0 sin levantar la API.

Uso:
    python scripts/run_pipeline.py "vision language models spatial grounding" --limit 60
    python scripts/run_pipeline.py "topic" --year-from 2022 --oa-only
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.ingest.downloader import download_open_access_pdfs
from backend.ingest.extractor import extract_all
from backend.graph.builder import build_graph
from backend.models import SearchQuery
from backend.search.aggregator import SearchAggregator
from backend.storage import db

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")


def main() -> None:
    parser = argparse.ArgumentParser(description="Pipeline litgap v0 (capas 1+2+4)")
    parser.add_argument("topic", help="Tema de busqueda en lenguaje natural")
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--year-from", type=int, default=None)
    parser.add_argument("--year-to", type=int, default=None)
    parser.add_argument("--oa-only", action="store_true",
                        help="Solo papers de acceso abierto")
    parser.add_argument("--skip-pdfs", action="store_true",
                        help="No descargar PDFs (grafo solo con metadata)")
    args = parser.parse_args()

    query = SearchQuery(
        topic=args.topic,
        limit=args.limit,
        year_from=args.year_from,
        year_to=args.year_to,
        open_access_only=args.oa_only,
    )

    aggregator = SearchAggregator()
    papers = aggregator.run(query)
    if not papers:
        print("La busqueda no devolvio resultados.")
        return
    aggregator.enrich_references(papers)

    if not args.skip_pdfs:
        download_open_access_pdfs(papers)
        extract_all(papers)

    graph = build_graph(papers)
    run_id = db.save_run(query.topic, graph)

    n_clusters = len({c for c in graph.clusters.values() if c != -1})
    print(f"\nCorrida guardada: {run_id}")
    print(f"Papers: {len(graph.papers)}")
    print(f"Aristas de citacion: {sum(1 for e in graph.edges if e.kind == 'citation')}")
    print(f"Aristas de similitud: {sum(1 for e in graph.edges if e.kind == 'similarity')}")
    print(f"Clusteres: {n_clusters}")
    print(f"\nVer el grafo: GET http://localhost:8000/runs/{run_id}")


if __name__ == "__main__":
    main()
