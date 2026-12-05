"""Verificacion de citas contra el texto fuente.

Convierte la promesa de "trazabilidad" en una comprobacion mecanica:
Una cita se considera verificada si aparece en el texto fuente tras
normalizar espacios, saltos de linea, guiones de corte de linea (muy
comunes en texto extraido de PDF: "limita-\ntions") y algunas ligaduras
tipograficas. Si la coincidencia exacta falla, se intenta una busqueda
difusa por ventana deslizante con un umbral alto, para tolerar errores
menores de OCR/extraccion sin aceptar citas inventadas.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher

_LIGATURES = {"\ufb01": "fi", "\ufb02": "fl", "\u2019": "'", "\u2018": "'",
              "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-"}

FUZZY_THRESHOLD = 0.92


def normalize(text: str) -> str:
    for src, dst in _LIGATURES.items():
        text = text.replace(src, dst)
    # Unir palabras cortadas por guion al final de linea.
    text = re.sub(r"-\s*\n\s*", "", text)
    # Colapsar cualquier whitespace a un espacio simple.
    text = re.sub(r"\s+", " ", text)
    return text.strip().lower()


def quote_in_text(quote: str, source: str) -> bool:
    q, s = normalize(quote), normalize(source)
    if not q or len(q) < 15:
        # Citas demasiado cortas no son evidencia util.
        return False
    if q in s:
        return True
    return _fuzzy_contains(q, s)


def _fuzzy_contains(needle: str, haystack: str) -> bool:
    n = len(needle)
    if n > len(haystack):
        return False
    step = max(1, n // 4)
    window = int(n * 1.1)
    best = 0.0
    for start in range(0, len(haystack) - n + 1, step):
        chunk = haystack[start : start + window]
        ratio = SequenceMatcher(None, needle, chunk).ratio()
        if ratio > best:
            best = ratio
        if best >= FUZZY_THRESHOLD:
            return True
    return False
