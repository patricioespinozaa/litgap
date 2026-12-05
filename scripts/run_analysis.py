"""CLI de la capa 3: Analiza los papers de una corrida existente.

Uso:
    python scripts/run_analysis.py run_ab12cd34ef --dry-run     # solo estima costo
    python scripts/run_analysis.py run_ab12cd34ef --max-papers 20
    LITGAP_LLM_BACKEND=ollama python scripts/run_analysis.py run_ab12cd34ef
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.analysis.extractor import analyze_corpus
from backend.storage import db

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")


def main() -> None:
    parser = argparse.ArgumentParser(description="Capa 3: Extraccion estructurada")
    parser.add_argument("run_id", help="ID de una corrida previa del pipeline")
    parser.add_argument("--max-papers", type=int, default=None)
    parser.add_argument("--dry-run", action="store_true",
                        help="Solo estimar costo, sin llamar al LLM")
    args = parser.parse_args()

    graph = db.load_run(args.run_id)
    if graph is None:
        print(f"Corrida no encontrada: {args.run_id}")
        sys.exit(1)

    results = analyze_corpus(graph.papers, max_papers=args.max_papers,
                             dry_run=args.dry_run)
    if args.dry_run:
        return

    with_lims = [r for r in results if r.limitations]
    print(f"\nAnalizados: {len(results)} papers")
    print(f"Con limitaciones declaradas: {len(with_lims)}")
    if results:
        mean_ver = sum(r.verification_rate for r in results) / len(results)
        print(f"Tasa media de verificacion de citas: {mean_ver:.0%}")
    low = [r for r in results if r.limitations and r.verification_rate < 0.5]
    if low:
        print(f"Atencion: {len(low)} papers con menos del 50% de citas verificadas")


if __name__ == "__main__":
    main()
