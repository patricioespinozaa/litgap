#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Analizador de Espacio en Disco
--------------------------------
Escanea tu carpeta de usuario (o la que le indiques) y genera un
reporte HTML mostrando qué está ocupando más espacio, agrupado por
tipo de archivo (imágenes, videos, PDFs, instaladores, etc.) y por
carpeta.

Uso:
    python analizador_espacio.py
    python analizador_espacio.py "D:\\Otra\\Carpeta"

No requiere instalar ninguna librería externa: solo usa la
librería estándar de Python 3.
"""

import os
import sys
import json
import time
import heapq
import webbrowser
from pathlib import Path
from datetime import datetime

# ---------------------------------------------------------------------------
# Configuración de categorías por extensión
# ---------------------------------------------------------------------------
CATEGORIAS = {
    "Imágenes": {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".svg", ".webp",
                 ".tiff", ".tif", ".ico", ".heic", ".raw", ".psd"},
    "Videos": {".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm",
               ".m4v", ".mpg", ".mpeg"},
    "Música/Audio": {".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a", ".wma"},
    "Documentos": {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt",
                   ".pptx", ".txt", ".odt", ".ods", ".csv", ".rtf"},
    "Comprimidos/Imágenes de disco": {".zip", ".rar", ".7z", ".tar",
                                       ".gz", ".iso", ".bz2"},
    "Instaladores/Ejecutables": {".exe", ".msi", ".msix", ".appx"},
    "Código/Proyectos": {".py", ".js", ".ts", ".jsx", ".tsx", ".html",
                         ".css", ".java", ".cpp", ".c", ".cs", ".php",
                         ".rb", ".go", ".rs", ".json", ".xml", ".sql"},
    "Juegos (guardado/mods conocidos)": {".pak", ".vpk", ".bsa", ".esp",
                                          ".esm"},
}

EXT_A_CATEGORIA = {}
for cat, exts in CATEGORIAS.items():
    for e in exts:
        EXT_A_CATEGORIA[e] = cat

CARPETAS_A_IGNORAR = {
    "$Recycle.Bin", "System Volume Information", "node_modules",
    ".git", "__pycache__",
}

TOP_N_ARCHIVOS = 40


def categorizar(nombre_archivo: str) -> str:
    ext = Path(nombre_archivo).suffix.lower()
    return EXT_A_CATEGORIA.get(ext, "Otros")


def tamano_legible(num_bytes: float) -> str:
    for unidad in ["B", "KB", "MB", "GB", "TB"]:
        if abs(num_bytes) < 1024.0:
            return f"{num_bytes:.2f} {unidad}"
        num_bytes /= 1024.0
    return f"{num_bytes:.2f} PB"


def escanear(raiz: Path):
    tam_categoria = {}
    cant_categoria = {}
    tam_carpeta_nivel1 = {}
    archivos_grandes = []  # heap de (tamaño, ruta)
    total_bytes = 0
    total_archivos = 0
    errores = 0

    inicio = time.time()
    print(f"Escaneando: {raiz}")
    print("Esto puede tardar unos minutos dependiendo de cuántos archivos tengas...\n")

    for carpeta_actual, subcarpetas, archivos in os.walk(raiz, topdown=True, onerror=lambda e: None):
        subcarpetas[:] = [d for d in subcarpetas if d not in CARPETAS_A_IGNORAR]

        try:
            rel = Path(carpeta_actual).relative_to(raiz)
            nivel1 = rel.parts[0] if rel.parts else "(raíz)"
        except ValueError:
            nivel1 = "(raíz)"

        for nombre in archivos:
            ruta_completa = os.path.join(carpeta_actual, nombre)
            try:
                tam = os.path.getsize(ruta_completa)
            except (OSError, PermissionError):
                errores += 1
                continue

            cat = categorizar(nombre)
            tam_categoria[cat] = tam_categoria.get(cat, 0) + tam
            cant_categoria[cat] = cant_categoria.get(cat, 0) + 1
            tam_carpeta_nivel1[nivel1] = tam_carpeta_nivel1.get(nivel1, 0) + tam
            total_bytes += tam
            total_archivos += 1

            if len(archivos_grandes) < TOP_N_ARCHIVOS:
                heapq.heappush(archivos_grandes, (tam, ruta_completa))
            elif tam > archivos_grandes[0][0]:
                heapq.heapreplace(archivos_grandes, (tam, ruta_completa))

        if total_archivos % 20000 == 0 and total_archivos > 0:
            print(f"  ...{total_archivos:,} archivos procesados, {tamano_legible(total_bytes)} hasta ahora")

    duracion = time.time() - inicio
    archivos_grandes.sort(key=lambda x: -x[0])

    print(f"\nListo. {total_archivos:,} archivos, {tamano_legible(total_bytes)} en {duracion:.1f}s")
    if errores:
        print(f"({errores:,} archivos no se pudieron leer por permisos, se ignoraron)")

    return {
        "raiz": str(raiz),
        "fecha": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "total_bytes": total_bytes,
        "total_archivos": total_archivos,
        "duracion_seg": round(duracion, 1),
        "categorias": [
            {"nombre": c, "bytes": b, "archivos": cant_categoria[c],
             "legible": tamano_legible(b)}
            for c, b in sorted(tam_categoria.items(), key=lambda x: -x[1])
        ],
        "carpetas": [
            {"nombre": n, "bytes": b, "legible": tamano_legible(b)}
            for n, b in sorted(tam_carpeta_nivel1.items(), key=lambda x: -x[1])[:25]
        ],
        "archivos_grandes": [
            {"ruta": r, "bytes": t, "legible": tamano_legible(t)}
            for t, r in archivos_grandes
        ],
    }


HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="UTF-8">
<title>Reporte de Espacio en Disco</title>
<style>
  :root {
    --bg: #0f1115; --card: #171a21; --border: #262b36;
    --text: #e6e8eb; --muted: #9aa3b2; --accent: #6ea8fe;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; padding: 32px; background: var(--bg); color: var(--text);
    font-family: -apple-system, "Segoe UI", Roboto, sans-serif;
  }
  h1 { font-size: 22px; margin: 0 0 4px; }
  .sub { color: var(--muted); font-size: 14px; margin-bottom: 28px; }
  .grid { display: grid; grid-template-columns: 1fr 1fr; gap: 20px; }
  @media (max-width: 900px) { .grid { grid-template-columns: 1fr; } }
  .card {
    background: var(--card); border: 1px solid var(--border);
    border-radius: 12px; padding: 20px; margin-bottom: 20px;
  }
  .card h2 { font-size: 15px; margin: 0 0 16px; color: var(--muted); font-weight: 600; text-transform: uppercase; letter-spacing: 0.04em;}
  .bar-row { margin-bottom: 12px; }
  .bar-label { display: flex; justify-content: space-between; font-size: 13px; margin-bottom: 4px; }
  .bar-track { background: #0b0d11; border-radius: 6px; height: 10px; overflow: hidden; }
  .bar-fill { height: 100%; background: linear-gradient(90deg, var(--accent), #a684ff); border-radius: 6px; }
  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  th, td { text-align: left; padding: 8px 6px; border-bottom: 1px solid var(--border); }
  th { color: var(--muted); font-weight: 600; }
  td.num { text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }
  td.ruta { word-break: break-all; color: var(--text); font-size: 12px; }
  .stats { display: flex; gap: 24px; margin-bottom: 24px; flex-wrap: wrap; }
  .stat { background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 16px 22px; }
  .stat .n { font-size: 22px; font-weight: 700; }
  .stat .l { font-size: 12px; color: var(--muted); }
</style>
</head>
<body>
  <h1>📊 Reporte de espacio en disco</h1>
  <div class="sub" id="sub"></div>
  <div class="stats" id="stats"></div>
  <div class="grid">
    <div class="card">
      <h2>Por tipo de archivo</h2>
      <div id="cat-bars"></div>
    </div>
    <div class="card">
      <h2>Por carpeta (nivel 1)</h2>
      <div id="folder-bars"></div>
    </div>
  </div>
  <div class="card">
    <h2>Archivos individuales más grandes</h2>
    <table>
      <thead><tr><th>Ruta</th><th style="text-align:right">Tamaño</th></tr></thead>
      <tbody id="files-body"></tbody>
    </table>
  </div>

<script>
const DATA = __DATA_JSON__;

document.getElementById('sub').textContent =
  `Carpeta: ${DATA.raiz}  •  Generado: ${DATA.fecha}  •  Escaneo: ${DATA.duracion_seg}s`;

const statsEl = document.getElementById('stats');
statsEl.innerHTML = `
  <div class="stat"><div class="n">${DATA.total_legible || ''}</div><div class="l">Espacio total escaneado</div></div>
  <div class="stat"><div class="n">${DATA.total_archivos.toLocaleString('es')}</div><div class="l">Archivos</div></div>
`;

function renderBars(containerId, items, maxItems) {
  const el = document.getElementById(containerId);
  const top = items.slice(0, maxItems);
  const max = Math.max(...top.map(i => i.bytes), 1);
  el.innerHTML = top.map(i => `
    <div class="bar-row">
      <div class="bar-label"><span>${i.nombre}</span><span>${i.legible}</span></div>
      <div class="bar-track"><div class="bar-fill" style="width:${(i.bytes/max*100).toFixed(1)}%"></div></div>
    </div>
  `).join('');
}

renderBars('cat-bars', DATA.categorias, 12);
renderBars('folder-bars', DATA.carpetas, 15);

document.getElementById('files-body').innerHTML = DATA.archivos_grandes.map(f => `
  <tr><td class="ruta">${f.ruta}</td><td class="num">${f.legible}</td></tr>
`).join('');
</script>
</body>
</html>
"""


def main():
    if len(sys.argv) > 1:
        raiz = Path(sys.argv[1]).expanduser()
    else:
        raiz = Path.home()

    if not raiz.exists():
        print(f"La carpeta no existe: {raiz}")
        sys.exit(1)

    datos = escanear(raiz)
    datos["total_legible"] = tamano_legible(datos["total_bytes"])

    html = HTML_TEMPLATE.replace("__DATA_JSON__", json.dumps(datos, ensure_ascii=False))

    salida = Path.cwd() / "reporte_espacio.html"
    salida.write_text(html, encoding="utf-8")
    print(f"\nReporte generado: {salida}")

    try:
        webbrowser.open(salida.as_uri())
    except Exception:
        pass


if __name__ == "__main__":
    main()
