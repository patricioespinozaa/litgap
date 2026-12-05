"""Capa 2b: Extraccion de texto estructurado de los PDFs.

Dos backends configurables via LITGAP_EXTRACTOR:

- "pymupdf" (default): Liviano, sin dependencias externas. Extrae el texto
  completo y detecta secciones por heuristica de encabezados. Suficiente
  para v0 y v1; la capa 3 (LLM) tolera bien secciones imperfectas.
- "grobid": Mejor estructura (TEI XML con secciones reales), pero requiere
  un servidor GROBID corriendo aparte (Java, ~4-8 GB de RAM el completo;
  la variante CRF es mas liviana). Recomendado solo cuando la calidad de
  la seccion de limitaciones importe (v2, capa 5).

El output se guarda como JSON por paper en data/texts/{uid}.json con la
forma {"full_text": str, "sections": {nombre: texto}}.
"""

from __future__ import annotations

import json
import logging
import re

from backend.config import settings
from backend.models import Paper

logger = logging.getLogger(__name__)

# Encabezados de seccion que nos interesan especialmente para las capas 3 y 5.
# El patron tolera numeracion ("6. Limitations", "VII. LIMITATIONS") y variantes.
SECTION_PATTERNS = {
    "abstract": r"abstract",
    "introduction": r"introduction",
    "related_work": r"related\s+works?|background",
    "methods": r"methods?|methodology|approach|proposed\s+method",
    "results": r"results?|experiments?|evaluation",
    "discussion": r"discussion",
    "limitations": r"limitations?|threats\s+to\s+validity",
    "future_work": r"future\s+works?|future\s+directions?",
    "conclusion": r"conclusions?",
}

_HEADING_RE = re.compile(
    r"^\s*(?:[0-9IVXivx]+[\.\)]?\s+)?(%s)\s*$"
    % "|".join(f"(?:{p})" for p in SECTION_PATTERNS.values()),
    re.IGNORECASE,
)


def extract_all(papers: list[Paper]) -> None:
    settings.text_dir.mkdir(parents=True, exist_ok=True)
    for paper in papers:
        if not paper.pdf_path:
            continue
        dest = settings.text_dir / f"{paper.uid}.json"
        if dest.exists():
            paper.text_path = str(dest)
            continue
        try:
            if settings.extractor == "grobid":
                doc = _extract_grobid(paper.pdf_path)
            else:
                doc = _extract_pymupdf(paper.pdf_path)
            dest.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
            paper.text_path = str(dest)
        except Exception:
            logger.exception("Fallo la extraccion de %s", paper.pdf_path)


def _extract_pymupdf(pdf_path: str) -> dict:
    import fitz  # PyMuPDF

    with fitz.open(pdf_path) as doc:
        pages = [page.get_text("text") for page in doc]
    full_text = "\n".join(pages)
    return {"full_text": full_text, "sections": _split_sections(full_text)}


def _split_sections(full_text: str) -> dict[str, str]:
    """Heuristica: Recorre lineas, y cuando una linea coincide con un
    encabezado conocido, abre una nueva seccion hasta el siguiente match."""
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in full_text.splitlines():
        match = _HEADING_RE.match(line.strip())
        if match:
            heading = match.group(1).lower()
            current = next(
                (name for name, pat in SECTION_PATTERNS.items()
                 if re.fullmatch(pat, heading, re.IGNORECASE)),
                None,
            )
            if current:
                sections.setdefault(current, [])
            continue
        if current:
            sections[current].append(line)
    return {name: "\n".join(lines).strip() for name, lines in sections.items() if lines}


def _extract_grobid(pdf_path: str) -> dict:
    import httpx
    from xml.etree import ElementTree as ET

    with open(pdf_path, "rb") as f:
        resp = httpx.post(
            f"{settings.grobid_url}/api/processFulltextDocument",
            files={"input": f},
            timeout=120,
        )
    resp.raise_for_status()
    tei_ns = {"tei": "http://www.tei-c.org/ns/1.0"}
    root = ET.fromstring(resp.text)
    sections: dict[str, str] = {}
    body_parts: list[str] = []
    for div in root.iterfind(".//tei:body//tei:div", tei_ns):
        head = div.findtext("tei:head", default="", namespaces=tei_ns)
        text = " ".join(
            "".join(p.itertext()) for p in div.iterfind("tei:p", tei_ns)
        ).strip()
        if not text:
            continue
        body_parts.append(text)
        for name, pat in SECTION_PATTERNS.items():
            if re.search(pat, head, re.IGNORECASE):
                sections[name] = sections.get(name, "") + ("\n" if name in sections else "") + text
                break
    abstract = " ".join(
        "".join(p.itertext())
        for p in root.iterfind(".//tei:profileDesc//tei:abstract//tei:p", tei_ns)
    ).strip()
    if abstract:
        sections.setdefault("abstract", abstract)
    return {"full_text": "\n\n".join(body_parts), "sections": sections}
