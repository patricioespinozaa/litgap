"""Capa 2a: Descarga de PDFs.

Politica estricta: Solo se descargan PDFs cuyo enlace proviene de fuentes
de acceso abierto (arXiv, best_oa_location de OpenAlex, openAccessPdf de
Semantic Scholar). Nunca se intenta acceder a contenido de paywall ni se
hacen workarounds. Si un paper no tiene PDF abierto, el pipeline sigue
funcionando con titulo + abstract (suficiente para la capa 4).
"""

from __future__ import annotations

import logging

import httpx

from backend.config import settings
from backend.models import Paper

logger = logging.getLogger(__name__)


def download_open_access_pdfs(papers: list[Paper]) -> None:
    settings.pdf_dir.mkdir(parents=True, exist_ok=True)
    client = httpx.Client(timeout=settings.request_timeout, follow_redirects=True)
    downloaded = skipped = failed = 0

    for paper in papers:
        url = paper.open_access.pdf_url
        if not (paper.open_access.is_oa and url):
            skipped += 1
            continue
        dest = settings.pdf_dir / f"{paper.uid}.pdf"
        if dest.exists():
            paper.pdf_path = str(dest)
            continue
        try:
            with client.stream("GET", url) as resp:
                if resp.status_code != 200:
                    failed += 1
                    continue
                content_type = resp.headers.get("content-type", "")
                if "pdf" not in content_type and not url.endswith(".pdf"):
                    # Muchas "pdf_url" son landing pages; no forzamos nada.
                    failed += 1
                    continue
                size = 0
                limit = settings.max_pdf_mb * 1024 * 1024
                with open(dest, "wb") as f:
                    for chunk in resp.iter_bytes():
                        size += len(chunk)
                        if size > limit:
                            raise ValueError("PDF excede el limite de tamano")
                        f.write(chunk)
            paper.pdf_path = str(dest)
            downloaded += 1
        except Exception:
            logger.exception("Fallo la descarga de %s", url)
            dest.unlink(missing_ok=True)
            failed += 1

    client.close()
    logger.info(
        "Descarga terminada: %d ok, %d sin PDF abierto, %d fallidos",
        downloaded, skipped, failed,
    )
