"""CLI de la capa 5: Sintetiza vacios candidatos de una corrida analizada.

Uso:
    python scripts/run_gaps.py run_ab12cd34ef
    LITGAP_GAP_INCLUDE_UNVERIFIED=true python scripts/run_gaps.py run_ab12cd34ef
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.gaps.synthesizer import synthesize_gaps
from backend.storage import db

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")


def main() -> None:
    parser = argparse.ArgumentParser(description="Capa 5: Deteccion de vacios")
    parser.add_argument("run_id", help="ID de una corrida ya analizada (capa 3)")
    args = parser.parse_args()

    graph = db.load_run(args.run_id)
    if graph is None:
        print(f"Corrida no encontrada: {args.run_id}")
        sys.exit(1)

    gaps = synthesize_gaps(args.run_id, graph)
    papers_by_uid = {p.uid: p for p in graph.papers}

    print(f"\n{'=' * 70}")
    print(f"Vacios candidatos: {len(gaps)}")
    print(f"{'=' * 70}")
    for gap in gaps:
        marker = "[NO RESUELTO EN CORPUS]" if gap.status == "unresolved_in_corpus" \
            else "[POSIBLEMENTE ABORDADO]"
        print(f"\n{marker} {gap.title}  (cluster {gap.cluster_id}, "
              f"soporte: {gap.support_count} papers)")
        print(f"  {gap.description}")
        print("  Evidencia:")
        for ev in gap.evidence:
            title = papers_by_uid[ev.uid].title if ev.uid in papers_by_uid else ev.uid
            print(f"    - {title[:70]}")
            print(f"      \"{ev.quote[:100]}...\"" if len(ev.quote) > 100
                  else f"      \"{ev.quote}\"")
        for res in gap.resolution:
            title = papers_by_uid[res.uid].title if res.uid in papers_by_uid else res.uid
            print(f"  Posible resolutor: {title[:70]}")
            print(f"    {res.rationale}")
        for caveat in gap.caveats:
            print(f"  Nota: {caveat}")


if __name__ == "__main__":
    main()
