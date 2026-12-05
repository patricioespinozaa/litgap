# Decisiones de diseno

Registro de las decisiones no obvias del proyecto, con su justificacion,
para revisores y colaboradores.

## 1. Frontend sin toolchain de Node

El plan original consideraba React + react-force-graph. Se opto por
HTML + JS estatico con force-graph (la libreria que react-force-graph
envuelve) servido por el propio FastAPI. Razones: (a) react-force-graph
no agrega capacidad de render, solo integracion con React; (b) eliminar
el build chain reduce la instalacion a `pip install` + `uvicorn`, lo que
baja la friccion de revision (JOSS exige que los revisores instalen y
corran la herramienta); (c) la API JSON queda identica, asi que migrar a
React en el futuro no requiere tocar el backend. Costo aceptado: El
frontend usa un CDN (unpkg) para force-graph; sin conexion, el grafo no
renderiza. Documentado en el README.

## 2. El LLM propone, el codigo valida (capas 3 y 5)

Toda salida del LLM que funcione como evidencia pasa por validacion
mecanica: Citas verbatim verificadas contra el texto fuente (capa 3), y
referencias por uid ancladas contra los datos realmente entregados al
modelo (capa 5). La evidencia que no ancla se descarta y queda en logs.
Motivacion: La carga de verificacion es el dolor central identificado en
la literatura de herramientas LLM para revision (arXiv:2512.11661), y
las citas inventadas son el modo de fallo tipico.

## 3. Estado "unresolved_in_corpus", nunca "unresolved"

El sistema solo puede afirmar que ningun paper del corpus analizado
declara resolver un vacio. Un paper externo puede resolverlo. El nombre
del estado, los caveats obligatorios y la nota fija del frontend
comunican ese alcance. Presentarlo de otra forma seria metodologicamente
indefendible.

## 4. Embeddings: Todo-o-nada por corrida

Se reutilizan los SPECTER v2 de Semantic Scholar cuando TODOS los papers
del corpus los tienen; si falta alguno, se recomputa el corpus completo
con bge-small-en-v1.5 local. Mezclar espacios vectoriales distintos
romperia el clustering silenciosamente.

## 5. Umbral de recurrencia >= 2 papers

Una limitacion declarada por un solo paper es la seccion de limitaciones
de ese paper, no un patron del cluster. El minimo es configurable
(gap_min_support) pero el default es 2 y el prompt de la etapa A lo
exige ademas explicitamente.

## 6. Candidatos a resolutor deliberadamente laxos (etapa B)

Ademas de los papers que citan a la evidencia, se incluyen los del mismo
cluster con anio igual o posterior. Los preprints recientes casi no se
citan entre si, y un falso candidato lo descarta la propia etapa B,
mientras que un resolutor real excluido nunca se recupera. Se prefirio
recall sobre precision en la candidatura.

## 7. Limitaciones conocidas del enfoque

- Las limitaciones auto-reportadas estan subreportadas y suavizadas
  (evidencia en BAGELS, arXiv:2505.18207). Trabajo futuro: Incorporar
  limitaciones senaladas por revisores (OpenReview) como segunda fuente.
- La heuristica de secciones de PyMuPDF falla con layouts atipicos;
  GROBID esta disponible como backend opcional.
- La corrida del pipeline es sincrona; corpus grandes deberian moverse a
  background tasks.
