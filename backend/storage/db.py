"""Persistencia minima en SQLite.

Cada corrida del pipeline se guarda como un "run" con su grafo serializado
en JSON. Suficiente para v0: El frontend pide el grafo completo de una
corrida y lo renderiza en el navegador. Migrar a tablas normalizadas (o a
DuckDB para analitica) recien cuando la capa 3 agregue extracciones por
paper que valga la pena consultar individualmente.
"""

from __future__ import annotations

import json
import sqlite3
import time
import uuid

from backend.config import settings
from backend.models import PaperGraph

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    topic TEXT NOT NULL,
    created_at REAL NOT NULL,
    graph_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS analyses (
    uid TEXT NOT NULL,
    model TEXT NOT NULL,
    created_at REAL NOT NULL,
    analysis_json TEXT NOT NULL,
    PRIMARY KEY (uid, model)
);
CREATE TABLE IF NOT EXISTS gaps (
    gap_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    created_at REAL NOT NULL,
    gap_json TEXT NOT NULL
);
"""


def _connect() -> sqlite3.Connection:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(settings.db_path)
    conn.executescript(SCHEMA)
    return conn


def save_run(topic: str, graph: PaperGraph) -> str:
    run_id = f"run_{uuid.uuid4().hex[:10]}"
    with _connect() as conn:
        conn.execute(
            "INSERT INTO runs (run_id, topic, created_at, graph_json) VALUES (?, ?, ?, ?)",
            (run_id, topic, time.time(), graph.model_dump_json()),
        )
    return run_id


def update_run(run_id: str, graph: PaperGraph) -> None:
    """Sobreescribe el grafo de una corrida existente (capa 'ampliar corpus')."""
    with _connect() as conn:
        conn.execute(
            "UPDATE runs SET graph_json = ? WHERE run_id = ?",
            (graph.model_dump_json(), run_id),
        )


def load_run(run_id: str) -> PaperGraph | None:
    with _connect() as conn:
        row = conn.execute(
            "SELECT graph_json FROM runs WHERE run_id = ?", (run_id,)
        ).fetchone()
    if not row:
        return None
    return PaperGraph(**json.loads(row[0]))


def save_analysis(analysis) -> None:
    """Guarda un PaperAnalysis (import diferido para evitar ciclos)."""
    with _connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO analyses (uid, model, created_at, analysis_json) "
            "VALUES (?, ?, ?, ?)",
            (analysis.uid, analysis.model, time.time(), analysis.model_dump_json()),
        )


def load_analysis(uid: str, model: str):
    from backend.analysis.schema import PaperAnalysis

    with _connect() as conn:
        row = conn.execute(
            "SELECT analysis_json FROM analyses WHERE uid = ? AND model = ?",
            (uid, model),
        ).fetchone()
    if not row:
        return None
    return PaperAnalysis(**json.loads(row[0]))


def load_analyses_for_uids(uids: list[str]) -> list:
    from backend.analysis.schema import PaperAnalysis

    if not uids:
        return []
    placeholders = ",".join("?" for _ in uids)
    with _connect() as conn:
        rows = conn.execute(
            f"SELECT analysis_json FROM analyses WHERE uid IN ({placeholders})",
            uids,
        ).fetchall()
    return [PaperAnalysis(**json.loads(r[0])) for r in rows]


def save_gaps(run_id: str, gaps: list) -> None:
    with _connect() as conn:
        conn.execute("DELETE FROM gaps WHERE run_id = ?", (run_id,))
        conn.executemany(
            "INSERT INTO gaps (gap_id, run_id, created_at, gap_json) VALUES (?, ?, ?, ?)",
            [(g.gap_id, run_id, time.time(), g.model_dump_json()) for g in gaps],
        )


def load_gaps(run_id: str) -> list:
    from backend.gaps.schema import CandidateGap

    with _connect() as conn:
        rows = conn.execute(
            "SELECT gap_json FROM gaps WHERE run_id = ?", (run_id,)
        ).fetchall()
    return [CandidateGap(**json.loads(r[0])) for r in rows]


def list_runs() -> list[dict]:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT run_id, topic, created_at FROM runs ORDER BY created_at DESC"
        ).fetchall()
    return [
        {"run_id": r[0], "topic": r[1], "created_at": r[2]} for r in rows
    ]
