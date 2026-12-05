# litgap (nombre provisional)

Framework open-source para mapear un campo de investigacion y detectar
vacios de investigacion con evidencia trazable. Este repositorio contiene
el pipeline completo (busqueda, ingesta, analisis LLM, grafo +
clustering, sintesis de vacios) y el frontend interactivo.

## Instalacion

```bash
python -m venv .venv
.venv\Scripts\activate        # Windows
pip install -e .
cp .env.example .env           # completar S2 API key y mailto de OpenAlex
```

Opcional (clustering por densidad): `pip install -e ".[hdbscan]"`

## Instalacion via Docker

```bash
cp .env.example .env           # completar S2 API key y mailto de OpenAlex
docker compose up --build
```

Levanta el servicio `app` (FastAPI + frontend, puerto 8000). El corpus
descargado y la base SQLite persisten en `./data` (montado como volumen).

Si usas `LITGAP_LLM_BACKEND=ollama`, `docker-compose.yml` apunta a
`http://host.docker.internal:11434` — reutiliza el Ollama que ya tengas
instalado nativamente en Windows/Mac (con el modelo ya descargado ahí),
en vez de levantar otro Ollama dentro de Docker y volver a bajar ~5GB
entre imagen y modelo. Requisito: tu Ollama nativo debe estar corriendo
(`ollama serve` o la app en bandeja del sistema) antes de `docker compose up`.
En Linux, `host.docker.internal` no resuelve por defecto: agrega
`extra_hosts: ["host.docker.internal:host-gateway"]` al servicio `app`
en `docker-compose.yml`, o usa la IP del host directamente.

Si preferís aislar todo dentro de Docker (sin depender del Ollama nativo),
se puede volver a agregar un servicio `ollama` propio — avisame y lo dejo
así en vez de la opcion actual.

## Uso rapido (CLI)

```bash
python scripts/run_pipeline.py "vision language models spatial grounding" --limit 60 --year-from 2022
```

## Uso via API

Todo endpoint que hace trabajo pesado (busqueda, analisis, deteccion de
vacios, ampliar un corpus) corre como job en background y devuelve un
`job_id` (202); el cliente hace polling de `GET /runs/jobs/{job_id}` para
ver la etapa actual (`stage`), cancelarlo (`POST /runs/jobs/{job_id}/cancel`)
y leer el resultado final (`result`) o el error.

```bash
uvicorn backend.api.main:app --reload

# Capa 1+2+4: Buscar y construir el grafo (job en background)
# POST /runs   {"topic": "...", "limit": 60}
# GET  /runs/{run_id}                 -> grafo JSON (nodos, aristas, clusteres)

# Capa 3: Extraccion de limitaciones (job en background)
# GET  /runs/{run_id}/analyze/estimate  -> costo estimado, sin gastar nada
# POST /runs/{run_id}/analyze
# GET  /runs/{run_id}/analyses

# Capa 5: Deteccion de vacios (job en background, requiere capa 3)
# POST /runs/{run_id}/gaps
# GET  /runs/{run_id}/gaps

# Verificar un vacio contra literatura externa (sincrono, no persiste nada)
# POST /search/quick   {"topic": "...", "limit": 20}

# Ampliar el corpus de una corrida existente (job en background)
# POST /runs/{run_id}/expand   {"topic": "..."} o {"external_papers": [...]}

# Subir un PDF propio (acceso legitimo no necesariamente OA) y agregarlo
# al corpus (job en background, multipart/form-data)
# POST /runs/{run_id}/papers/upload   file=<pdf>, title=..., year=... (opcional)

# Reporte exportable en Markdown: vacios detectados + estadisticas del corpus
# GET /runs/{run_id}/report
```

## Capa 3: Analisis LLM (v1)

```bash
# Via CLI (sincrono, para scripting/CI):
python scripts/run_analysis.py <run_id> --dry-run     # solo estima costo
python scripts/run_analysis.py <run_id> --max-papers 20
LITGAP_LLM_BACKEND=ollama python scripts/run_analysis.py <run_id>

# Via API/frontend: GET /runs/{run_id}/analyze/estimate para el costo,
# luego POST /runs/{run_id}/analyze (job en background, ver arriba).
```

Garantias de trazabilidad: Cada limitacion y trabajo futuro extraido
incluye una cita verbatim que el sistema verifica mecanicamente contra el
texto fuente (tolerando guiones de corte de linea y ligaduras del PDF).
Las citas no verificables quedan marcadas y degradan la confianza del
paper en la futura capa 5. Las extracciones se cachean en SQLite por
(paper, modelo): Repetir una corrida no repite el gasto.

## Capa 5: Deteccion de vacios (v2)

```bash
python scripts/run_gaps.py <run_id>
# O via API/frontend: POST /runs/{run_id}/gaps (job en background),
# luego GET /runs/{run_id}/gaps
```

Funcionamiento en dos etapas por cluster: (A) el LLM agrupa las
limitaciones verificadas recurrentes en vacios candidatos con evidencia
referenciada por paper; (B) para cada vacio, se construye el conjunto de
posibles resolutores (papers del corpus que citan a la evidencia, o del
mismo cluster y mas recientes) y se pregunta si alguno declara abordarlo.

Regla de anclaje: El LLM propone, el codigo valida. Toda evidencia
devuelta se comprueba contra las limitaciones realmente extraidas; la
que no ancla se descarta, y los vacios con soporte de menos de 2 papers
distintos se descartan completos. Lo mismo aplica a los resolutores de
la etapa B: Referencias a papers fuera del corpus se eliminan.

Honestidad de alcance: El estado de un vacio es "unresolved_in_corpus" o
"possibly_addressed", nunca una afirmacion absoluta sobre el campo. Cada
vacio incluye caveats obligatorios (evidencia proveniente solo de
abstracts, alcance limitado al corpus) que el frontend debe mostrar.

## Evaluacion (eval/)

`eval/compare_survey.py` implementa el protocolo de evaluacion contra
surveys: Se extraen a mano los vacios que los autores humanos de un
survey identificaron, se corre el pipeline sobre los mismos papers, y un
LLM juez empareja ambos conjuntos (full / partial / none) para estimar
cobertura. Los matches deben revisarse manualmente antes de reportarse.

## Frontend interactivo

```bash
uvicorn backend.api.main:app
# Abrir http://localhost:8000
```

Flujo: buscar (landing -> "New search") construye el corpus; el stepper
debajo del header deja correr "Extract limitations" (capa 3, con estimado
de costo previo) y "Detect gaps" (capa 5) sin salir del navegador. El
panel izquierdo tiene tres pestañas (Gaps / Clusters / Papers); en un
vacio candidato, "Verify in literature" abre una busqueda liviana
(`POST /search/quick`, sin persistir) para chequear si ya existe trabajo
externo, con la opcion de agregar papers seleccionados al corpus
(`POST /runs/{run_id}/expand`) y recalcular el grafo. "Expand corpus" en
el stepper hace lo mismo por tema en vez de por resultados puntuales.
"Upload PDF" agrega un paper propio (acceso legitimo pero no
necesariamente de acceso abierto publico) al corpus; queda marcado como
"Uploaded" en vez de "OA" en la tabla de Papers y en el reporte. La
pestaña Gaps tiene ademas "Export report", que descarga un reporte en
Markdown de los vacios detectados con su evidencia, resolutores, caveats
y estadisticas de salud del corpus (`GET /runs/{run_id}/report`).

Grafo de fuerza (canvas) con nodos coloreados por cluster (glow +
resaltado de vecinos al pasar el mouse) y tamano por citas; aristas de
citacion (solidas, dirigidas) y de similitud (punteadas, filtrables). Al
seleccionar un vacio candidato, sus papers de evidencia se resaltan con
anillo rojo y los posibles resolutores en verde; clic en un nodo (o fila
de la tabla de Papers, o el buscador del header) abre el detalle del
paper con sus limitaciones extraidas, marcando las citas no verificadas.

Sin build chain: HTML + JS estatico servido por FastAPI, con force-graph
via CDN (requiere conexion para cargar la libreria). Justificacion en
docs/design-decisions.md.

## Tests

```bash
pip install -e ".[dev]"
python -m pytest tests/ -q
```

La suite (24 tests) cubre deduplicacion entre fuentes, heuristica de
secciones, verificacion de citas, flujo de la capa 3 con cache, el
anclaje y descarte de alucinaciones de la capa 5, el reporte exportable
y la subida manual de PDFs. No requiere red ni API keys: Los backends
LLM se sustituyen por dobles deterministas.

## Decisiones de diseno (v0)

- **Embeddings**: Se reutilizan los SPECTER v2 que Semantic Scholar entrega
  gratis por API. Fallback local con bge-small-en-v1.5 (CPU) cuando algun
  paper del corpus no los trae; en ese caso se recomputa todo el corpus
  para no mezclar espacios vectoriales incompatibles.
- **Grafo de citacion**: OpenAlex como fuente primaria (referenced_works
  viene incluido en la busqueda, sin requests extra); Semantic Scholar
  como enriquecimiento bajo demanda.
- **Extraccion de PDF**: PyMuPDF con heuristica de secciones por defecto;
  GROBID como backend opcional configurable para cuando la calidad de la
  seccion de limitaciones importe (capa 5).
- **Clustering**: KMeans con k automatico por silhouette (determinista,
  sin dependencias pesadas); HDBSCAN+UMAP como extra opcional.
- **Acceso abierto estricto**: Solo se descargan PDFs con enlace de acceso
  abierto declarado por la fuente. Sin PDF, el paper participa igual del
  grafo con titulo + abstract.
- **Alcance de los vacios (futuro, v2)**: Todo vacio detectado se reporta
  como "no resuelto dentro del corpus analizado", nunca como afirmacion
  absoluta sobre el estado del campo.

## Documentacion

- docs/design-decisions.md: Decisiones no obvias y su justificacion.
- docs/CONTRIBUTING.md: Entorno de desarrollo y reglas del proyecto.
- docs/product-audit.md: Auditoria de producto/UX, funcionalidades
  faltantes y roadmap priorizado.

## Estructura

```
backend/
  models.py        Modelos Pydantic compartidos (Paper, PaperGraph, ...)
  config.py        Configuracion via variables de entorno LITGAP_*
  search/          Capa 1: S2 + OpenAlex + arXiv + deduplicacion
  ingest/          Capa 2: Descarga OA + extraccion de texto y secciones
  graph/           Capa 4: Embeddings, aristas, clustering
  storage/         SQLite (corridas serializadas)
  api/             FastAPI para el frontend
scripts/           CLIs del pipeline (busqueda, analisis, vacios)
frontend/          Grafo interactivo (HTML + JS, sin build chain)
tests/             Suite pytest (sin red ni API keys)
eval/              Evaluacion contra surveys humanos
docs/              Decisiones de diseno y guia de contribucion
```
