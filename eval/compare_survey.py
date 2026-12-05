"""Evaluacion de la capa 5 contra vacios identificados por humanos.

Protocolo (seccion 5 del brief):
1. Elegir un survey publicado del dominio y extraer MANUALMENTE los vacios
   que sus autores identifican en discusion/conclusiones. Guardarlos en un
   JSON: {"survey": "cita del survey", "gaps": [{"id": "h1", "text": "..."}]}
2. Correr el pipeline completo sobre los papers que el survey cubre.
3. Este script empareja cada vacio humano con los vacios de la herramienta
   usando el LLM como juez (match total / parcial / nulo), y reporta
   cobertura y precision aproximadas.

El juicio LLM es orientativo: Para el paper, cada match debe revisarse a
mano y reportarse con ejemplos concretos, no solo con el numero.

Uso:
    python eval/compare_survey.py run_ab12cd34ef eval/surveys/vlm_grounding.json
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.analysis.llm_client import get_backend
from backend.analysis.prompts import parse_model_json
from backend.storage import db

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

JUDGE_SYSTEM = """Eres un juez imparcial. Comparas un vacio de investigacion \
identificado por autores humanos de un survey con una lista de vacios detectados \
por una herramienta automatica. Responde UNICAMENTE con JSON:
{"match": "full" | "partial" | "none", "tool_gap_id": "string | null", \
"rationale": "string, 1 frase"}
"full" = mismo vacio en esencia; "partial" = se solapan pero difieren en alcance; \
"none" = ningun vacio de la herramienta corresponde."""


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluacion contra survey humano")
    parser.add_argument("run_id")
    parser.add_argument("survey_json", type=Path)
    args = parser.parse_args()

    human = json.loads(args.survey_json.read_text())
    tool_gaps = db.load_gaps(args.run_id)
    if not tool_gaps:
        print("La corrida no tiene vacios sintetizados (correr scripts/run_gaps.py)")
        sys.exit(1)

    tool_list = "\n".join(
        f"- id={g.gap_id}: {g.title}. {g.description}" for g in tool_gaps
    )
    backend = get_backend()

    results = []
    for hgap in human["gaps"]:
        prompt = (
            f"Vacio identificado por humanos:\n\"{hgap['text']}\"\n\n"
            f"Vacios detectados por la herramienta:\n{tool_list}\n\n"
            "Responde solo con el JSON."
        )
        raw = backend.complete(JUDGE_SYSTEM, prompt)
        try:
            verdict = parse_model_json(raw)
        except json.JSONDecodeError:
            verdict = {"match": "error", "tool_gap_id": None, "rationale": ""}
        results.append({"human_gap": hgap, "verdict": verdict})
        print(f"[{verdict.get('match', '?').upper():8}] {hgap['text'][:70]}")
        if verdict.get("rationale"):
            print(f"           {verdict['rationale']}")

    matched = sum(1 for r in results if r["verdict"].get("match") in ("full", "partial"))
    total = len(results)
    matched_ids = {
        r["verdict"].get("tool_gap_id") for r in results
        if r["verdict"].get("match") in ("full", "partial")
    }
    print(f"\nCobertura: {matched}/{total} vacios humanos con match (full o partial)")
    print(f"Vacios de la herramienta sin correspondencia humana: "
          f"{len(tool_gaps) - len(matched_ids & {g.gap_id for g in tool_gaps})} "
          f"de {len(tool_gaps)} (revisar a mano: Pueden ser hallazgos validos "
          "no cubiertos por el survey, o ruido)")

    out = Path(f"eval/results_{args.run_id}.json")
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(results, indent=2, ensure_ascii=False))
    print(f"Detalle guardado en {out}")


if __name__ == "__main__":
    main()
