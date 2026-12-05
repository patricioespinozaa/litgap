"""Configuracion centralizada.

Todo se puede sobreescribir via variables de entorno con prefijo LITGAP_,
o con un archivo .env en la raiz del repo (ver .env.example).
"""

from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="LITGAP_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # --- Capa 1: Busqueda ---
    # API key de Semantic Scholar (opcional pero muy recomendada: sin ella el
    # rate limit compartido es severo). Se pide gratis en semanticscholar.org.
    s2_api_key: str = ""
    # Email para el "polite pool" de OpenAlex (mejora rate limits, es gratis).
    openalex_mailto: str = ""
    request_timeout: float = 30.0
    # Pausa minima entre requests al mismo proveedor, en segundos.
    provider_min_interval: float = 1.1

    # --- Logging ---
    log_level: str = "INFO"

    # --- Capa 2: Ingesta ---
    data_dir: Path = Path("data")
    max_pdf_mb: int = 40
    # Backend de extraccion: "pymupdf" (default, liviano) o "grobid".
    extractor: str = "pymupdf"
    grobid_url: str = "http://localhost:8070"

    # --- Capa 3: Analisis LLM ---
    # Backend: "anthropic" (motor principal) u "ollama" (local, gratuito).
    llm_backend: str = "anthropic"
    anthropic_api_key: str = ""
    # Modelo economico para extraccion estructurada; subir a un modelo
    # mayor solo si la calidad de extraccion lo requiere.
    anthropic_model: str = "claude-haiku-4-5"
    llm_max_output_tokens: int = 1500
    # Precios por millon de tokens para la estimacion de costo.
    # VERIFICAR contra la tabla vigente en anthropic.com/pricing antes de
    # confiar en la estimacion; cambian con el tiempo y por modelo.
    price_input_per_mtok: float = 1.0
    price_output_per_mtok: float = 5.0
    # Ollama (modo local economico).
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:3b-instruct"
    ollama_num_ctx: int = 8192

    # --- Capa 5: Deteccion de vacios ---
    # Minimo de papers por cluster para intentar sintesis.
    gap_min_cluster_size: int = 4
    # Minimo de papers distintos con evidencia anclada por vacio.
    gap_min_support: int = 2
    # Incluir citas no verificadas como evidencia (queda registrado en caveats).
    gap_include_unverified: bool = False

    # --- Capa 4: Grafo ---
    # Modelo local de embeddings de fallback (corre en CPU sin problema).
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    # Umbral de similitud coseno para crear aristas semanticas.
    similarity_threshold: float = 0.72
    # Maximo de aristas semanticas por nodo (k vecinos mas cercanos).
    similarity_top_k: int = 5
    # Clustering: "kmeans_auto" (default, sin deps extra) o "hdbscan".
    clustering_method: str = "kmeans_auto"

    @property
    def pdf_dir(self) -> Path:
        return self.data_dir / "pdfs"

    @property
    def text_dir(self) -> Path:
        return self.data_dir / "texts"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "litgap.sqlite"


settings = Settings()
