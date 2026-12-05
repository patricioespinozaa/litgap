"""Esquema del output de la capa 5 (vacios candidatos).

Terminologia deliberada: El estado es "unresolved_in_corpus" y no
"unresolved", porque el sistema solo puede afirmar que ningun paper DEL
CORPUS ANALIZADO declara resolver el vacio. Puede existir un paper fuera
del corpus que lo resuelva; la herramienta nunca afirma lo contrario y
el frontend y el paper deben comunicar exactamente eso.
"""

from __future__ import annotations

from typing import Literal, Optional
from pydantic import BaseModel, Field


class GapEvidence(BaseModel):
    # Paper que declara la limitacion que respalda el vacio.
    uid: str
    # Cita verbatim (proveniente de la capa 3, ya verificada contra el PDF).
    quote: str
    # Resultado del anclaje programatico: La dupla (uid, quote) existe entre
    # las limitaciones extraidas en la capa 3. Lo llena el codigo, no el LLM.
    grounded: bool = False


class ResolutionEvidence(BaseModel):
    # Paper del corpus que posiblemente aborda el vacio.
    uid: str
    # Explicacion corta de por que su contribucion lo abordaria.
    rationale: str
    # El uid existe realmente en el conjunto de candidatos entregado al LLM.
    grounded: bool = False


class CandidateGap(BaseModel):
    gap_id: str
    run_id: str
    cluster_id: int
    # Titulo corto del vacio (una linea) y descripcion sintetizada.
    title: str
    description: str
    evidence: list[GapEvidence] = Field(default_factory=list)
    status: Literal["unresolved_in_corpus", "possibly_addressed"] = "unresolved_in_corpus"
    resolution: list[ResolutionEvidence] = Field(default_factory=list)
    # Numero de papers distintos con evidencia anclada.
    support_count: int = 0
    # Notas de confiabilidad que el frontend debe mostrar junto al vacio
    # (ej. proporcion de evidencia proveniente de extracciones abstract_only).
    caveats: list[str] = Field(default_factory=list)
    model: str = ""


# Esquemas JSON mostrados al modelo (anotados a mano, igual que en capa 3).

STAGE_A_JSON_SPEC = """{
  "gaps": [
    {
      "title": "string - nombre corto del vacio recurrente, en ingles",
      "description": "string - 2 a 4 frases sintetizando el vacio y por que \
persiste a traves de los papers, en ingles",
      "evidence": [
        {
          "uid": "string - ID del paper EXACTAMENTE como aparece en la lista dada",
          "quote": "string - una de las citas dadas para ese paper, copiada VERBATIM"
        }
      ]
    }
  ]
}"""

STAGE_B_JSON_SPEC = """{
  "addressed": "boolean - true solo si algun candidato declara abordar el vacio",
  "resolution": [
    {
      "uid": "string - ID del paper candidato, EXACTAMENTE como aparece en la lista",
      "rationale": "string - 1 o 2 frases citando que parte de su contribucion \
aborda el vacio"
    }
  ]
}"""
