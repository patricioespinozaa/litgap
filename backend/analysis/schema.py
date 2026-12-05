"""Esquema del output de la capa 3 (extraccion estructurada por paper).

El campo critico para la capa 5 es "limitations": Cada limitacion incluye
la cita verbatim del texto original ("source_quote") y un flag "verified"
que el modulo verify.py llena comprobando que esa cita realmente existe
en el texto fuente. Las limitaciones no verificables se conservan pero
quedan marcadas, y la capa 5 debera tratarlas con menor confianza.
"""

from __future__ import annotations

from typing import Optional
from pydantic import BaseModel, Field


class StatedLimitation(BaseModel):
    # Parafrasis corta de la limitacion, en una frase.
    summary: str
    # Cita textual del paper que respalda la limitacion. Obligatoria:
    # el prompt instruye al modelo a omitir limitaciones sin cita.
    source_quote: str
    # Seccion de la que proviene la cita, si el modelo la identifica.
    section: Optional[str] = None
    # Lo llena verify.py, nunca el LLM.
    verified: bool = False


class FutureWorkItem(BaseModel):
    summary: str
    source_quote: str
    verified: bool = False


class PaperAnalysis(BaseModel):
    """Extraccion estructurada de un paper."""

    uid: str
    research_question: Optional[str] = None
    method: Optional[str] = None
    contribution: Optional[str] = None
    datasets: list[str] = Field(default_factory=list)
    limitations: list[StatedLimitation] = Field(default_factory=list)
    future_work: list[FutureWorkItem] = Field(default_factory=list)

    # Metadata de la corrida.
    model: str = ""
    # "sections" si hubo texto completo estructurado, "abstract_only" si no.
    input_kind: str = ""
    input_tokens_est: int = 0
    # Fraccion de citas verificadas contra el texto fuente (0.0 - 1.0).
    verification_rate: float = 0.0


# Esquema JSON que se le muestra al modelo dentro del prompt. Se mantiene
# a mano (y no autogenerado desde Pydantic) para poder anotarlo con
# instrucciones inline, que mejoran la adherencia del modelo.
EXTRACTION_JSON_SPEC = """{
  "research_question": "string | null - problema o pregunta que el paper aborda",
  "method": "string | null - enfoque o metodo principal, una o dos frases",
  "contribution": "string | null - contribucion principal declarada por los autores",
  "datasets": ["string - nombres de datasets usados; lista vacia si no aplica"],
  "limitations": [
    {
      "summary": "string - parafrasis en una frase de UNA limitacion declarada",
      "source_quote": "string - cita VERBATIM y continua del texto que la declara",
      "section": "string | null - seccion de origen si es identificable"
    }
  ],
  "future_work": [
    {
      "summary": "string - parafrasis de UNA linea de trabajo futuro sugerida",
      "source_quote": "string - cita VERBATIM y continua del texto"
    }
  ]
}"""
