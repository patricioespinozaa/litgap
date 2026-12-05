# Auditoría de producto y UX — litgap

Informe de consultoría de producto + UX/UI. Alcance: `frontend/`,
`docs/design-decisions.md`, `backend/api/main.py`. Fecha: 2026-08-07.

Formato: lista priorizada y accionable. Cada hallazgo está anclado a
archivo y comportamiento verificado en el código.

## Decisiones de producto (resueltas)

Estas cuatro decisiones no se podían resolver leyendo código; quedaron
en manos del autor del proyecto. Resolución:

1. **¿Mono-usuario o equipo?** → **Ambas.** Litgap es tanto para un
   investigador auditando su propio campo como para un equipo/lab.
   Consecuencia: colaboración y comparación entre corridas suben de
   prioridad en el roadmap (antes eran prescindibles).
2. **¿Permitir PDFs no-OA subidos a mano?** → **Sí.** El usuario puede
   subir sus propios papers (a los que tiene acceso legítimo, ej.
   institucional) y almacenarlos en la base, aunque no sean de acceso
   abierto público. Rompe parcialmente la garantía de "acceso abierto
   estricto" de design-decisions.md — se debe comunicar en la UI que
   ese paper específico fue agregado manualmente, no descubierto por
   una fuente abierta.
3. **¿Público objetivo?** → Comunidad open-source **y** investigadores
   (no solo revisores técnicos de JOSS). Onboarding y claridad de
   jerga siguen siendo relevantes a corto plazo, no solo "nice to have".
4. **¿Qué exportar primero?** → **Reporte narrativo exportable**
   (Markdown, con caveats y evidencia) antes que BibTeX estructurado.

## 1. Diagnóstico de la interfaz actual

### Flujo de trabajo y feedback de jobs

| Prioridad | Esfuerzo | Hallazgo |
|---|---|---|
| Alta | M | El overlay de job (`app.js:567-614`, `startJob`/`pollJob`) solo muestra `job.stage` como texto plano — sin contador de progreso (paper N de M) ni resultados parciales visibles durante una extracción de varios minutos. |
| Media | S | El estimado de costo de la capa 3 usa `confirm()` nativo del navegador (`app.js:813`), rompiendo la identidad visual del resto del producto y bloqueando el hilo principal. |
| Media | S | Cancelar un job solo muestra un toast genérico "Cancelled.", sin aclarar que las extracciones ya cacheadas en SQLite (por paper+modelo) se conservan. |
| Baja | S | Los errores solo viven 5s en un toast (`showToast(..., 5000)`); no hay log/panel para revisar qué papers fallaron en la ingesta o extracción. |

### Grafo: legibilidad y densidad

| Prioridad | Esfuerzo | Hallazgo |
|---|---|---|
| Alta | S | `CLUSTER_PALETTE` (`app.js:15-18`) tiene 12 colores; el color se asigna con `cluster % length` (`app.js:139`) — el cluster 0 y el 12 quedan visualmente idénticos en corpus grandes. |
| Media | M | El toolbar del grafo (`#graph-toolbar`) no tiene filtros por año/OA/citas directamente sobre el canvas — solo se puede ordenar la tabla de Papers, que no re-filtra qué se dibuja. |
| Baja | S | `renderGapsPanel()` concatena toda la evidencia sin truncar (`app.js:365-394`); una tarjeta con 6+ papers de soporte queda muy larga en un panel de 320px fijo. |

### Accesibilidad

| Prioridad | Esfuerzo | Hallazgo |
|---|---|---|
| Media | S | Las pestañas Gaps/Clusters/Papers (`index.html:64-66`) no usan el patrón ARIA tabs (`role="tab"`, `aria-selected`, `aria-controls`). |
| Baja | S | `--text-faint: #5c6188` sobre `--bg-1: #0b0d18` se usa en `.caveat` (11px) — justo el texto que comunica los límites metodológicos del vacío es el menos legible de la tarjeta. |
| Baja | M | El grafo (canvas) no tiene alternativa de navegación por teclado; la pestaña Papers mitiga parcialmente. |

### Responsive / mobile

| Prioridad | Esfuerzo | Hallazgo |
|---|---|---|
| Media | L | No existe un solo `@media (max-width)` en `styles.css` — solo hay media queries para `prefers-color-scheme`. Paneles y diálogos son de ancho fijo; el layout de 3 columnas no cabe en pantallas angostas. |

## 2. Funcionalidades faltantes o débiles

Evaluadas contra el objetivo del producto: que un investigador confíe
en un vacío detectado lo suficiente como para citarlo. No hay ningún
endpoint de exportación en `backend/api/main.py` (verificado por grep
contra todas las rutas registradas antes de esta auditoría).

- **Exportar resultados** — sin BibTeX/RIS, sin reporte en
  Markdown/PDF, sin CSV del corpus. *(Resuelto: implementado en esta
  sesión — ver más abajo.)*
- **Anotar/guardar vacíos** — sin persistencia de triage manual
  (marcar revisado/relevante/descartado, notas propias).
- **Comparar corridas** — el run switcher carga una corrida a la vez;
  sin diff entre dos corridas del mismo tema tras un "Expand corpus".
- **Salud del corpus visible** — el principio "el LLM propone, el
  código valida" no tiene un agregado visible en la UI (% OA, % citas
  verificadas); solo existe por-paper en el detalle. *(Resuelto
  parcialmente en esta sesión — badge en el header.)*
- **Filtros avanzados en el grafo** — ver Diagnóstico §1.
- **Historial de corridas con metadata** — sin estado (¿corrió capa 3?
  ¿capa 5?), sin renombrar/archivar, sin costo acumulado en USD.
- **Onboarding para primer uso** — el landing es tagline + botón, sin
  tema de ejemplo ni glosario de jerga (cluster, resolver, "unresolved
  in corpus").
- **Subir papers propios** — *(Resuelto: implementado en esta sesión
  — ver más abajo.)*
- **Colaboración** — sin vínculo de solo-lectura para compartir una
  corrida; requiere diseño de autenticación/permisos que excede el
  alcance de esta sesión.

## 3. Posicionamiento frente a herramientas existentes

| | litgap | Elicit | Connected Papers | ResearchRabbit | Litmaps |
|---|---|---|---|---|---|
| Vacíos explícitos con evidencia verificada | **Sí** | Síntesis, sin anclaje mecánico | No | No | No |
| Trazabilidad cita↔fuente verificada por código | **Sí** | No | N/A | N/A | N/A |
| Grafo de citación + similitud | Sí (funcional) | No | Sí, pulido | Sí, pulido | Sí, pulido |
| Exportar (BibTeX/CSV/reporte) | Parcial (reporte MD, sesión actual) | Sí | Sí | Sí | Sí |
| Colecciones / alertas de nuevos papers | No | Parcial | No | Sí, núcleo | Sí |
| Open-source / self-hosted | **Sí** | No | No | No | No |
| Onboarding / time-to-value | Débil | Rápido | Rápido | Rápido | Rápido |

**Lectura:** litgap no compite en pulido de exploración visual —ahí ya
ganaron Connected Papers y ResearchRabbit—, compite en que puede
*probar* lo que dice. Esa fortaleza vivía solo en el backend/docs; el
frontend debería hacerla tan visible como el grafo mismo.

## 4. Quick wins vs. roadmap

**Esta semana (bajo riesgo)** — implementados en esta sesión salvo que
se indique lo contrario:

1. Reemplazar `confirm()` del estimado de costo por `<dialog>` propio.
2. Extender la paleta de clusters para no repetir color en el 13°+.
3. `role="tablist"`/`aria-selected` en las pestañas.
4. Toast de cancelación aclarando qué progreso se conserva.
5. "Mostrar más" en tarjetas de vacío con evidencia larga.
6. Badge de % OA / % citas verificadas en el header.
7. Subir contraste de `--text-faint` / caveats.

**Roadmap (funcionalidad nueva):**

1. Reporte exportable (Markdown) — **implementado en esta sesión.**
2. Subida manual de PDFs propios al corpus — **implementado en esta
   sesión.**
3. Progreso granular de jobs (paper N de M) vía SSE o polling con contador.
4. Filtros de grafo por año/OA/citas.
5. Comparación entre dos corridas del mismo tema — prioridad subida
   tras confirmar uso en equipo.
6. Onboarding con corrida de ejemplo precargada + glosario inline.
7. Colaboración: vínculo de solo-lectura para compartir una corrida —
   requiere decisión de diseño sobre autenticación/permisos antes de
   encarar la implementación.
8. Export estructurado (BibTeX/RIS) como segunda vía de exportación.
