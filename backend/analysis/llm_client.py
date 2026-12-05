"""Backends de LLM para la capa 3 (modo hibrido configurable).

Dos implementaciones detras de la misma interfaz:

- AnthropicBackend: Motor principal. Modelo economico por defecto para
  extraccion estructurada; configurable a un modelo mayor si la calidad
  lo amerita.
- OllamaBackend: Fallback local gratuito para desarrollo y para el "modo
  local economico" (v3 del brief). Pensado para modelos de 3B cuantizados
  que entran en una GPU de 6 GB (ej. qwen2.5:3b-instruct, llama3.2:3b).
  Menor calidad de extraccion; util para iterar prompts sin gastar API.

Seleccion via LITGAP_LLM_BACKEND = "anthropic" | "ollama".
"""

from __future__ import annotations

import logging
import time
from typing import Protocol

import httpx

from backend.config import settings

logger = logging.getLogger(__name__)


class LLMBackend(Protocol):
    model_name: str

    def complete(self, system: str, user: str) -> str:
        """Devuelve el texto de la respuesta del modelo."""
        ...


class AnthropicBackend:
    URL = "https://api.anthropic.com/v1/messages"

    def __init__(self):
        if not settings.anthropic_api_key:
            raise RuntimeError(
                "Falta LITGAP_ANTHROPIC_API_KEY. Alternativa sin costo: "
                "LITGAP_LLM_BACKEND=ollama con un modelo local."
            )
        self.model_name = settings.anthropic_model
        self._client = httpx.Client(
            timeout=120,
            headers={
                "x-api-key": settings.anthropic_api_key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
        )

    def complete(self, system: str, user: str) -> str:
        payload = {
            "model": self.model_name,
            "max_tokens": settings.llm_max_output_tokens,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        }
        for attempt in range(4):
            resp = self._client.post(self.URL, json=payload)
            if resp.status_code == 429 or resp.status_code >= 500:
                wait = float(resp.headers.get("retry-after", 2 ** (attempt + 1)))
                logger.warning("Anthropic HTTP %s, reintento en %ss", resp.status_code, wait)
                time.sleep(wait)
                continue
            resp.raise_for_status()
            data = resp.json()
            return "".join(
                block.get("text", "")
                for block in data.get("content", [])
                if block.get("type") == "text"
            )
        resp.raise_for_status()
        return ""


class OllamaBackend:
    def __init__(self):
        self.model_name = settings.ollama_model
        self._client = httpx.Client(timeout=300)
        self._url = f"{settings.ollama_url}/api/chat"

    def complete(self, system: str, user: str) -> str:
        resp = self._client.post(
            self._url,
            json={
                "model": self.model_name,
                "stream": False,
                # format=json activa el modo JSON de Ollama, que ayuda a los
                # modelos chicos a no romper el esquema.
                "format": "json",
                "options": {"temperature": 0.0, "num_ctx": settings.ollama_num_ctx},
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            },
        )
        resp.raise_for_status()
        return (resp.json().get("message") or {}).get("content", "")


def get_backend() -> LLMBackend:
    if settings.llm_backend == "ollama":
        return OllamaBackend()
    return AnthropicBackend()


def estimate_tokens(text: str) -> int:
    """Aproximacion barata: ~4 caracteres por token en ingles."""
    return max(1, len(text) // 4)


def estimate_cost_usd(input_tokens: int, output_tokens: int) -> float:
    """Estimacion con los precios configurados. Los defaults en config.py
    deben verificarse contra la tabla de precios vigente de Anthropic."""
    return (
        input_tokens * settings.price_input_per_mtok
        + output_tokens * settings.price_output_per_mtok
    ) / 1_000_000
