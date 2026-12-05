"""Prompts de la capa 5: Sintesis de vacios (etapa A) y chequeo de
resolucion dentro del corpus (etapa B).

Diseno anti-alucinacion consistente con la capa 3:
- La etapa A solo puede agrupar limitaciones que se le entregan; no puede
  proponer vacios "interesantes" sin evidencia. La instruccion exige >= 2
  papers por vacio, y el codigo vuelve a exigirlo tras el anclaje.
- La etapa B solo puede senalar resolutores dentro de la lista entregada,
  y con racional basado en las contribuciones extraidas, no en su
  conocimiento del campo. Un modelo con buen conocimiento previo tendera
  a "recordar" papers externos: El prompt lo prohibe y el anclaje por uid
  lo descarta si ocurre.
"""

from __future__ import annotations

from backend.analysis.schema import PaperAnalysis
from backend.gaps.schema import STAGE_A_JSON_SPEC, STAGE_B_JSON_SPEC
from backend.models import Paper

STAGE_A_SYSTEM = """Eres un asistente de sintesis de literatura cientifica. Recibes \
limitaciones y trabajo futuro declarados por los autores de un grupo de papers \
relacionados. Tu tarea es identificar LIMITACIONES RECURRENTES: Aquellas que aparecen, \
con distinta redaccion, en DOS O MAS papers del grupo.

Reglas estrictas:
1. Solo puedes usar las limitaciones entregadas. No agregues conocimiento propio del \
campo ni vacios que "sabes" que existen pero no estan en la evidencia dada.
2. Cada vacio debe tener evidencia de al menos 2 papers DISTINTOS. Si ninguna \
limitacion se repite entre papers, devuelve una lista vacia: Es un resultado valido.
3. En "evidence", copia los uid y las citas EXACTAMENTE como se te dieron. No las \
edites ni las resumas.
4. Responde UNICAMENTE con JSON valido segun el esquema. Sin texto adicional."""

STAGE_B_SYSTEM = """Eres un asistente de analisis de literatura cientifica. Se te da \
un vacio de investigacion candidato y una lista de papers con sus contribuciones \
declaradas. Tu tarea es decidir si alguno de ESOS papers declara abordar el vacio.

Reglas estrictas:
1. Solo puedes senalar papers de la lista entregada, referenciados por su uid exacto.
2. Basate unicamente en las contribuciones y metodos entregados, no en tu conocimiento \
previo del campo. Si recuerdas un paper externo que resuelve el vacio, IGNORALO: Esta \
fuera del alcance del analisis.
3. "addressed" es true solo con evidencia clara en las contribuciones dadas. Ante la \
duda, false.
4. Responde UNICAMENTE con JSON valido segun el esquema. Sin texto adicional."""


def build_stage_a_prompt(
    papers: list[Paper], analyses: list[PaperAnalysis]
) -> str:
    by_uid = {p.uid: p for p in papers}
    blocks = []
    for analysis in analyses:
        paper = by_uid.get(analysis.uid)
        if paper is None:
            continue
        lines = [f"### Paper {analysis.uid}: \"{paper.title}\" ({paper.year or '?'})"]
        for lim in analysis.limitations:
            lines.append(f"- LIMITATION: \"{lim.source_quote}\"")
        for fw in analysis.future_work:
            lines.append(f"- FUTURE WORK: \"{fw.source_quote}\"")
        blocks.append("\n".join(lines))

    return f"""Limitaciones y trabajo futuro declarados por los papers de un cluster tematico:

{chr(10).join(blocks)}

Esquema JSON de respuesta:
{STAGE_A_JSON_SPEC}

Identifica los vacios recurrentes (evidencia de 2 o mas papers distintos). Responde solo con el JSON."""


def build_stage_b_prompt(
    gap_title: str, gap_description: str,
    candidates: list[Paper], analyses_by_uid: dict[str, PaperAnalysis],
) -> str:
    blocks = []
    for paper in candidates:
        analysis = analyses_by_uid.get(paper.uid)
        contribution = (analysis.contribution if analysis else None) or "(sin extraccion)"
        method = (analysis.method if analysis else None) or ""
        blocks.append(
            f"### Paper {paper.uid}: \"{paper.title}\" ({paper.year or '?'})\n"
            f"- CONTRIBUTION: {contribution}\n"
            + (f"- METHOD: {method}" if method else "")
        )

    return f"""Vacio de investigacion candidato:
TITULO: {gap_title}
DESCRIPCION: {gap_description}

Papers del corpus que podrian abordarlo (posteriores o citantes de la evidencia):

{chr(10).join(blocks)}

Esquema JSON de respuesta:
{STAGE_B_JSON_SPEC}

Responde solo con el JSON."""
