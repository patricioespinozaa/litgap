"""Prompts de la capa 3 y construccion del input por paper.

Principios de diseno del prompt (alineados con el brief, seccion 3):
- Solo limitaciones DECLARADAS por los autores, nunca inferidas. Si el
  paper no declara limitaciones, la lista va vacia; eso es un resultado
  valido y no un fallo.
- Cada limitacion exige cita verbatim continua. Es preferible perder una
  limitacion que inventar una cita: Las citas se verifican despues contra
  el texto fuente y las no verificables degradan la confianza del paper
  completo en la capa 5.
- El input se arma con presupuesto: Las secciones con mayor densidad de
  limitaciones van primero y completas; la introduccion va truncada; el
  resto se omite. Si no hay texto completo, se usa abstract + TLDR y el
  prompt lo declara explicitamente para que el modelo no finja acceso al
  paper entero.
"""

from __future__ import annotations

import json

from backend.models import Paper
from backend.analysis.schema import EXTRACTION_JSON_SPEC

SYSTEM_PROMPT = """Eres un asistente de extraccion de informacion de papers cientificos. \
Tu unica tarea es extraer informacion estructurada EXPLICITAMENTE presente en el texto \
que se te entrega. Reglas estrictas:
1. NUNCA inventes ni infieras limitaciones o trabajo futuro que los autores no declaran. \
Si no hay limitaciones declaradas en el texto entregado, devuelve una lista vacia.
2. Toda "source_quote" debe ser una cita VERBATIM y CONTINUA del texto entregado, \
copiada exactamente, de entre 10 y 60 palabras. Si no puedes citar textualmente una \
limitacion, NO la incluyas.
3. Responde UNICAMENTE con un objeto JSON valido que siga el esquema dado. Sin texto \
antes ni despues, sin markdown, sin comentarios.
4. Los campos "summary", "research_question", "method" y "contribution" se escriben en \
ingles (el idioma de los papers), de forma concisa."""

# Presupuesto en caracteres por seccion (aprox 4 chars por token).
SECTION_BUDGET: list[tuple[str, int]] = [
    ("abstract", 2000),
    ("limitations", 8000),
    ("future_work", 4000),
    ("discussion", 6000),
    ("conclusion", 4000),
    ("introduction", 3000),
]


def build_input_text(paper: Paper, sections: dict[str, str] | None) -> tuple[str, str]:
    """Devuelve (texto_de_entrada, input_kind)."""
    if sections:
        parts = []
        for name, budget in SECTION_BUDGET:
            text = sections.get(name)
            if text:
                truncated = text[:budget]
                parts.append(f"## {name.upper()}\n{truncated}")
        if parts:
            return "\n\n".join(parts), "sections"
    # Fallback: Solo metadata. El prompt lo declara para evitar que el
    # modelo simule conocer secciones que no recibio.
    fallback = f"## TITLE\n{paper.title}\n\n## ABSTRACT\n{paper.abstract or ''}"
    if paper.tldr:
        fallback += f"\n\n## TLDR (resumen automatico de Semantic Scholar)\n{paper.tldr}"
    return fallback, "abstract_only"


def build_user_prompt(paper: Paper, input_text: str, input_kind: str) -> str:
    scope_note = (
        "Se te entrega el texto de las secciones mas relevantes del paper."
        if input_kind == "sections"
        else "ATENCION: Solo se te entrega titulo y abstract (no hay texto completo "
        "disponible). Extrae unicamente lo que el abstract declare; lo normal en este "
        "caso es que 'limitations' y 'future_work' queden vacios."
    )
    return f"""Paper: "{paper.title}" ({paper.year or 'anio desconocido'})

{scope_note}

Esquema JSON de respuesta:
{EXTRACTION_JSON_SPEC}

Texto del paper:
<paper>
{input_text}
</paper>

Responde solo con el JSON."""


def parse_model_json(raw: str) -> dict:
    """Parseo tolerante: Quita fences de markdown si el modelo desobedece,
    y recorta al primer/ultimo brace como ultimo recurso."""
    text = raw.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:]
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            return json.loads(text[start : end + 1])
        raise
