/* Frontend de litgap.
 *
 * Sin framework ni build chain: force-graph (canvas) via CDN, fetch a la
 * API de FastAPI que sirve esta misma pagina. Ver docs/design-decisions.md
 * para la justificacion frente a React + react-force-graph.
 *
 * Flujo: Search -> Extract limitations -> Detect gaps, con "Expand corpus"
 * y "Verify in literature" para refinar sin salir de la corrida. Toda
 * operacion pesada corre como job en background (backend/api/main.py);
 * este archivo hace polling generico via startJob()/pollJob().
 */

"use strict";

const CLUSTER_PALETTE = [
  "#00e5ff", "#b06bff", "#ff9f6e", "#3ee0a8", "#ff5d9e",
  "#6ea8fe", "#f2cc60", "#7ce38b", "#d2a8ff", "#e36b6b", "#56d4dd", "#f0883e",
];
const NOISE_COLOR = "#4a4f6b";

function hslToHex(h, s, l) {
  // drawNode() concatena sufijos de alpha en hex (ej. `${color}66`) para el
  // glow: el color generado tiene que ser #rrggbb, no una cadena hsl().
  s /= 100;
  l /= 100;
  const k = (n) => (n + h / 30) % 12;
  const a = s * Math.min(l, 1 - l);
  const f = (n) => l - a * Math.max(-1, Math.min(k(n) - 3, Math.min(9 - k(n), 1)));
  const toHex = (x) => Math.round(x * 255).toString(16).padStart(2, "0");
  return `#${toHex(f(0))}${toHex(f(8))}${toHex(f(4))}`;
}

function clusterColor(id) {
  if (id < CLUSTER_PALETTE.length) return CLUSTER_PALETTE[id];
  // Mas clusters que colores curados: en vez de repetir (modulo), generamos
  // un tono nuevo por angulo dorado, que nunca coincide exactamente con uno
  // ya usado y mantiene buena separacion perceptual entre clusters vecinos.
  const hue = (id * 137.508) % 360;
  return hslToHex(hue, 75, 62);
}

const state = {
  runId: null,
  allRuns: [],
  papersByUid: new Map(),
  analysesByUid: new Map(),
  clustersByUid: {},
  gaps: [],
  selectedGap: null,
  evidenceUids: new Set(),
  resolverUids: new Set(),
  showSimilarity: true,
  showLabels: false,
  allLinks: [],
  selectedUid: null,
  hoverUid: null,
  hoverNeighbors: new Set(),
  focusCluster: null,
  papersSort: { key: "citation_count", dir: "desc" },
};

const jobState = { id: null, stepEl: null, onDone: null };
let verifyGap = null;
let verifyResults = [];

// --- Helpers ---

async function fetchJSON(path, options) {
  const resp = await fetch(path, options);
  if (!resp.ok) {
    const body = await resp.json().catch(() => ({}));
    throw new Error(body.detail || `HTTP ${resp.status}`);
  }
  return resp.json();
}

function escapeHtml(text) {
  const div = document.createElement("div");
  div.textContent = text ?? "";
  return div.innerHTML;
}

function truncate(text, n) {
  if (!text) return "";
  return text.length > n ? text.slice(0, n - 1) + "…" : text;
}

function linkEndpointId(x) {
  return typeof x === "object" && x !== null ? x.id : x;
}

function getCluster(uid) {
  return state.clustersByUid ? state.clustersByUid[uid] : undefined;
}

function showToast(message, type = "info", ms = 5000) {
  const container = document.getElementById("toast-container");
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = message;
  container.appendChild(el);
  setTimeout(() => el.remove(), ms);
}

function showWorkspace() {
  document.getElementById("landing").hidden = true;
  document.getElementById("app-main").hidden = false;
  document.getElementById("pipeline-stepper").hidden = false;
  document.getElementById("header-stats").hidden = false;
  document.getElementById("node-search").hidden = false;
  document.getElementById("node-search-input").disabled = false;
  // #graph-container tenia ancho/alto 0 mientras #app-main estaba hidden;
  // el canvas necesita su tamano real ahora que es visible.
  graph.width(graphElem.clientWidth).height(graphElem.clientHeight);
}

function showLanding() {
  document.getElementById("landing").hidden = false;
  document.getElementById("app-main").hidden = true;
  document.getElementById("pipeline-stepper").hidden = true;
  document.getElementById("header-stats").hidden = true;
  document.getElementById("node-search").hidden = true;
}

// --- Grafo (force-graph) ---

const graphElem = document.getElementById("graph");
const graph = ForceGraph()(graphElem)
  .backgroundColor("#070811")
  .nodeLabel((n) => `${n.title} (${n.year ?? "?"})`)
  .nodeVal(nodeRadius)
  .nodeColor(nodeBaseColor)
  .nodeCanvasObjectMode(() => "replace")
  .nodeCanvasObject(drawNode)
  .linkColor(linkColor)
  .linkLineDash((l) => (l.kind === "similarity" ? [3, 3] : null))
  .linkDirectionalArrowLength((l) => (l.kind === "citation" ? 4 : 0))
  .linkDirectionalArrowRelPos(1)
  .onNodeClick((node) => selectNode(node.id))
  .onNodeHover(onNodeHover)
  .onBackgroundClick(() => {
    state.selectedUid = null;
    forceRedraw();
  });

function nodeRadius(node) {
  return Math.max(2, Math.log2(2 + (node.citationCount || 0)));
}

function forceRedraw() {
  // force-graph no expone un metodo "refresh": re-asignar los mismos
  // datos es el patron estandar para forzar un repintado (ej. tras
  // cambiar hover/seleccion) sin reiniciar la simulacion de fuerzas.
  graph.graphData(graph.graphData());
}

function nodeBaseColor(node) {
  if (state.resolverUids.has(node.id)) return "#3ee0a8";
  if (node.cluster === -1 || node.cluster === undefined) return NOISE_COLOR;
  return clusterColor(node.cluster);
}

function isDimmed(node) {
  const dimmedByHover = state.hoverUid && node.id !== state.hoverUid && !state.hoverNeighbors.has(node.id);
  const dimmedByFocus = state.focusCluster !== null && node.cluster !== state.focusCluster;
  return dimmedByHover || dimmedByFocus;
}

function drawNode(node, ctx, globalScale) {
  if (!Number.isFinite(node.x) || !Number.isFinite(node.y)) return;
  const r = nodeRadius(node);
  const color = nodeBaseColor(node);
  const dim = isDimmed(node);

  ctx.save();
  ctx.globalAlpha = dim ? 0.15 : 1;

  const glowR = r * 3.2;
  const glow = ctx.createRadialGradient(node.x, node.y, 0, node.x, node.y, glowR);
  glow.addColorStop(0, `${color}66`);
  glow.addColorStop(1, `${color}00`);
  ctx.fillStyle = glow;
  ctx.beginPath();
  ctx.arc(node.x, node.y, glowR, 0, 2 * Math.PI);
  ctx.fill();

  ctx.beginPath();
  ctx.arc(node.x, node.y, r, 0, 2 * Math.PI);
  ctx.fillStyle = color;
  ctx.fill();

  if (state.evidenceUids.has(node.id)) {
    ctx.beginPath();
    ctx.arc(node.x, node.y, r + 3 / globalScale, 0, 2 * Math.PI);
    ctx.lineWidth = 2 / globalScale;
    ctx.strokeStyle = "#ff5d7a";
    ctx.stroke();
  }
  if (node.id === state.selectedUid) {
    ctx.beginPath();
    ctx.arc(node.x, node.y, r + 5.5 / globalScale, 0, 2 * Math.PI);
    ctx.lineWidth = 2 / globalScale;
    ctx.strokeStyle = "#00e5ff";
    ctx.stroke();
  }
  ctx.restore();

  if (state.showLabels && !dim && globalScale > 2.2) {
    ctx.save();
    ctx.font = `${12 / globalScale}px sans-serif`;
    ctx.textAlign = "center";
    ctx.fillStyle = "#e9ecfb";
    ctx.fillText(truncate(node.title, 30), node.x, node.y + r + 12 / globalScale);
    ctx.restore();
  }
}

function linkColor(l) {
  const s = linkEndpointId(l.source);
  const t = linkEndpointId(l.target);
  const touchesHover = state.hoverUid && (s === state.hoverUid || t === state.hoverUid);
  const dimmedByHover = state.hoverUid && !touchesHover;
  const dimmedByFocus = state.focusCluster !== null &&
    (getCluster(s) !== state.focusCluster || getCluster(t) !== state.focusCluster);
  const dim = dimmedByHover || dimmedByFocus;
  return l.kind === "citation"
    ? (dim ? "rgba(0, 229, 255, 0.08)" : "rgba(0, 229, 255, 0.55)")
    : (dim ? "rgba(176, 107, 255, 0.06)" : "rgba(176, 107, 255, 0.35)");
}

function onNodeHover(node) {
  state.hoverUid = node ? node.id : null;
  state.hoverNeighbors = new Set();
  if (node) {
    for (const l of state.allLinks) {
      const s = linkEndpointId(l.source);
      const t = linkEndpointId(l.target);
      if (s === node.id) state.hoverNeighbors.add(t);
      if (t === node.id) state.hoverNeighbors.add(s);
    }
  }
  graphElem.style.cursor = node ? "pointer" : "default";
  forceRedraw();
}

function selectNode(uid, opts = {}) {
  const node = graph.graphData().nodes.find((n) => n.id === uid);
  if (!node) return;
  state.selectedUid = uid;
  if (opts.center) {
    graph.centerAt(node.x, node.y, 600);
    graph.zoom(3, 600);
  }
  showPaperDetail(node);
  forceRedraw();
}

function visibleLinks() {
  return state.showSimilarity
    ? state.allLinks
    : state.allLinks.filter((l) => l.kind === "citation");
}

// --- Carga de corridas ---

async function loadRunList() {
  state.allRuns = await fetchJSON("/runs");
  renderRunListMenu();
  renderRecentRunsGrid();
}

function renderRecentRunsGrid() {
  const grid = document.getElementById("recent-runs-grid");
  const empty = document.getElementById("recent-runs-empty");
  grid.innerHTML = "";
  empty.style.display = state.allRuns.length ? "none" : "block";
  for (const run of state.allRuns) {
    const card = document.createElement("div");
    card.className = "run-card";
    const date = new Date(run.created_at * 1000).toLocaleDateString();
    card.innerHTML =
      `<div class="run-card-title">${escapeHtml(run.topic)}</div>` +
      `<div class="run-card-date">${date}</div>`;
    card.addEventListener("click", () => loadRun(run.run_id));
    grid.appendChild(card);
  }
}

function renderRunListMenu() {
  const filterVal = (document.getElementById("run-search-input").value || "").toLowerCase();
  const listEl = document.getElementById("run-list-menu");
  listEl.innerHTML = "";
  const filtered = state.allRuns.filter((r) => r.topic.toLowerCase().includes(filterVal));
  for (const run of filtered) {
    const div = document.createElement("div");
    div.className = "dropdown-item" + (run.run_id === state.runId ? " active" : "");
    const date = new Date(run.created_at * 1000).toLocaleDateString();
    div.innerHTML =
      `<span class="item-title">${escapeHtml(run.topic)}</span>` +
      `<span class="item-meta">${date}</span>`;
    div.addEventListener("click", () => {
      document.getElementById("run-switcher-menu").hidden = true;
      loadRun(run.run_id);
    });
    listEl.appendChild(div);
  }
}

async function loadRun(runId) {
  state.runId = runId;
  clearGapSelection();
  state.selectedUid = null;
  state.focusCluster = null;

  const [graphData, analyses, gaps] = await Promise.all([
    fetchJSON(`/runs/${runId}`),
    fetchJSON(`/runs/${runId}/analyses`).catch(() => []),
    fetchJSON(`/runs/${runId}/gaps`).catch(() => []),
  ]);

  state.papersByUid = new Map(graphData.papers.map((p) => [p.uid, p]));
  state.analysesByUid = new Map(analyses.map((a) => [a.uid, a]));
  state.gaps = gaps;
  state.clustersByUid = graphData.clusters;

  const nodes = graphData.papers.map((p) => ({
    id: p.uid,
    title: p.title,
    year: p.year,
    citationCount: p.citation_count,
    cluster: graphData.clusters[p.uid],
  }));
  state.allLinks = graphData.edges.map((e) => ({
    source: e.source,
    target: e.target,
    kind: e.kind,
  }));

  graph.graphData({ nodes, links: visibleLinks() });
  showWorkspace();

  const run = state.allRuns.find((r) => r.run_id === runId);
  document.getElementById("run-switcher-label").textContent = run ? run.topic : runId;

  renderGapsPanel();
  renderClustersPanel();
  renderPapersPanel();
  updateHeaderStats();
  updateStepper();

  setTimeout(() => graph.zoomToFit(400, 60), 250);
}

function updateHeaderStats() {
  document.getElementById("stat-papers").textContent = state.papersByUid.size;
  document.getElementById("stat-edges").textContent = state.allLinks.length;
  document.getElementById("stat-clusters").textContent =
    new Set(Object.values(state.clustersByUid)).size;
  document.getElementById("stat-gaps").textContent = state.gaps.length;

  // Salud del corpus: cuanto de lo que se ve en el grafo esta respaldado
  // por texto completo (no solo abstract) y por citas verificadas contra
  // el PDF. Es el mismo principio de "el LLM propone, el codigo valida"
  // que sostiene la capa 5, pero agregado a nivel corrida en vez de
  // enterrado en el detalle de cada paper.
  const papers = [...state.papersByUid.values()];
  const oaCount = papers.filter((p) => p.open_access && p.open_access.is_oa).length;
  const oaPct = papers.length ? Math.round((100 * oaCount) / papers.length) : 0;
  document.getElementById("stat-oa").textContent = `${oaPct}%`;

  const verifiedWrap = document.getElementById("stat-verified-wrap");
  const analyses = [...state.analysesByUid.values()];
  if (analyses.length) {
    const meanRate = analyses.reduce((sum, a) => sum + (a.verification_rate ?? 1), 0) / analyses.length;
    document.getElementById("stat-verified").textContent = `${Math.round(meanRate * 100)}%`;
    verifiedWrap.hidden = false;
  } else {
    verifiedWrap.hidden = true;
  }
}

function updateStepper() {
  document.getElementById("step-search").dataset.state = "done";
  document.getElementById("step-analyze").dataset.state =
    state.analysesByUid.size ? "done" : "pending";
  document.getElementById("step-gaps").dataset.state =
    state.gaps.length ? "done" : "pending";
}

// --- Panel de vacios ---

function renderGapsPanel() {
  const list = document.getElementById("gaps-list");
  const hint = document.getElementById("gaps-hint");
  list.innerHTML = "";
  hint.style.display = state.gaps.length ? "none" : "block";
  document.getElementById("export-report-btn").disabled = !state.gaps.length;

  for (const gap of state.gaps) {
    const li = document.createElement("li");
    li.className = "gap-item";
    li.dataset.gapId = gap.gap_id;

    const unresolved = gap.status === "unresolved_in_corpus";
    const statusLabel = unresolved ? "UNRESOLVED IN CORPUS" : "POSSIBLY ADDRESSED";

    const EVIDENCE_VISIBLE = 2;
    const evidenceItems = gap.evidence.map((ev) => {
      const paper = state.papersByUid.get(ev.uid);
      const title = paper ? escapeHtml(paper.title) : ev.uid;
      return `<div class="evidence-quote">"${escapeHtml(ev.quote)}"<br>` +
        `<strong>${title}</strong></div>`;
    });
    // Un vacio con muchos papers de soporte puede generar una tarjeta muy
    // larga en el panel de 320px; se colapsa el resto detras de un toggle.
    const evidenceHtml = evidenceItems.length > EVIDENCE_VISIBLE
      ? evidenceItems.slice(0, EVIDENCE_VISIBLE).join("") +
        `<div class="evidence-extra" hidden>${evidenceItems.slice(EVIDENCE_VISIBLE).join("")}</div>` +
        `<button type="button" class="evidence-toggle">Show ${evidenceItems.length - EVIDENCE_VISIBLE} more quote(s)</button>`
      : evidenceItems.join("");

    const resolversHtml = gap.resolution
      .map((r) => {
        const paper = state.papersByUid.get(r.uid);
        const title = paper ? escapeHtml(paper.title) : r.uid;
        return `<div class="resolver-note">Possible resolver: ${title} - ` +
          `${escapeHtml(r.rationale)}</div>`;
      })
      .join("");

    const caveatsHtml = gap.caveats
      .map((c) => `<div class="caveat">Note: ${escapeHtml(c)}</div>`)
      .join("");

    li.innerHTML =
      `<div class="gap-status ${unresolved ? "unresolved" : "addressed"}">${statusLabel}</div>` +
      `<div class="gap-title">${escapeHtml(gap.title)}</div>` +
      `<div class="gap-support">${gap.support_count} supporting papers, ` +
      `cluster ${gap.cluster_id}</div>` +
      `<div class="gap-evidence">` +
      `<div>${escapeHtml(gap.description)}</div>` +
      evidenceHtml + resolversHtml + caveatsHtml +
      `<div class="gap-actions"><button type="button" class="verify-btn">Verify in literature</button></div>` +
      `</div>`;

    li.addEventListener("click", (event) => {
      if (event.target.closest(".verify-btn") || event.target.closest(".evidence-toggle")) return;
      selectGap(gap, li);
    });
    li.querySelector(".verify-btn").addEventListener("click", (event) => {
      event.stopPropagation();
      openVerifyDialog(gap);
    });
    const evidenceToggle = li.querySelector(".evidence-toggle");
    if (evidenceToggle) {
      evidenceToggle.addEventListener("click", (event) => {
        event.stopPropagation();
        const extra = li.querySelector(".evidence-extra");
        const nowHidden = !extra.hidden;
        extra.hidden = nowHidden;
        evidenceToggle.textContent = nowHidden
          ? `Show ${evidenceItems.length - EVIDENCE_VISIBLE} more quote(s)`
          : "Show fewer";
      });
    }
    list.appendChild(li);
  }
}

function selectGap(gap, elem) {
  const wasSelected = state.selectedGap === gap.gap_id;
  clearGapSelection();
  if (wasSelected) {
    forceRedraw();
    return;
  }
  state.selectedGap = gap.gap_id;
  elem.classList.add("selected");
  state.evidenceUids = new Set(gap.evidence.map((ev) => ev.uid));
  state.resolverUids = new Set(gap.resolution.map((r) => r.uid));
  forceRedraw();
}

function clearGapSelection() {
  state.selectedGap = null;
  state.evidenceUids = new Set();
  state.resolverUids = new Set();
  document
    .querySelectorAll(".gap-item.selected")
    .forEach((el) => el.classList.remove("selected"));
}

// --- Panel de clusters ---

function renderClustersPanel() {
  const list = document.getElementById("clusters-list");
  const hint = document.getElementById("clusters-hint");
  list.innerHTML = "";

  const counts = new Map();
  for (const p of state.papersByUid.values()) {
    const c = state.clustersByUid[p.uid] ?? -1;
    if (!counts.has(c)) counts.set(c, { count: 0, years: [] });
    const entry = counts.get(c);
    entry.count += 1;
    if (p.year) entry.years.push(p.year);
  }
  const ids = [...counts.keys()].sort((a, b) => a - b);
  hint.style.display = ids.length ? "none" : "block";

  for (const id of ids) {
    const { count, years } = counts.get(id);
    const avgYear = years.length
      ? Math.round(years.reduce((a, b) => a + b, 0) / years.length)
      : null;
    const li = document.createElement("li");
    li.className = "cluster-item" + (state.focusCluster === id ? " active" : "");
    const color = id === -1 ? NOISE_COLOR : clusterColor(id);
    li.innerHTML =
      `<span class="cluster-swatch" style="background:${color}"></span>` +
      `<span>${id === -1 ? "Unclustered" : "Cluster " + id}</span>` +
      `<span class="cluster-meta">${count} papers${avgYear ? " · ~" + avgYear : ""}</span>`;
    li.addEventListener("click", () => {
      state.focusCluster = state.focusCluster === id ? null : id;
      renderClustersPanel();
      forceRedraw();
    });
    list.appendChild(li);
  }
}

// --- Panel de papers ---

function renderPapersPanel() {
  const tbody = document.getElementById("papers-tbody");
  const filterVal = (document.getElementById("papers-filter").value || "").toLowerCase();
  let papers = [...state.papersByUid.values()].filter((p) =>
    p.title.toLowerCase().includes(filterVal)
  );

  const { key, dir } = state.papersSort;
  papers.sort((a, b) => {
    let av = key === "title" ? (a.title || "").toLowerCase() : a[key] ?? -Infinity;
    let bv = key === "title" ? (b.title || "").toLowerCase() : b[key] ?? -Infinity;
    if (av < bv) return dir === "asc" ? -1 : 1;
    if (av > bv) return dir === "asc" ? 1 : -1;
    return 0;
  });

  tbody.innerHTML = "";
  for (const p of papers) {
    const tr = document.createElement("tr");
    tr.innerHTML =
      `<td>${escapeHtml(p.title)}</td>` +
      `<td>${p.year ?? "?"}</td>` +
      `<td>${p.citation_count ?? "?"}</td>` +
      `<td>${
        p.open_access && p.open_access.is_oa ? '<span class="oa-badge">OA</span>' :
        p.open_access && p.open_access.source === "manual" ? '<span class="manual-badge">Uploaded</span>' : ""
      }</td>`;
    tr.addEventListener("click", () => selectNode(p.uid, { center: true }));
    tbody.appendChild(tr);
  }
}

function setupPapersPanelControls() {
  document.getElementById("papers-filter").addEventListener("input", renderPapersPanel);
  document.querySelectorAll("#papers-table th[data-sort]").forEach((th) => {
    th.addEventListener("click", () => {
      const key = th.dataset.sort;
      if (state.papersSort.key === key) {
        state.papersSort.dir = state.papersSort.dir === "asc" ? "desc" : "asc";
      } else {
        state.papersSort = { key, dir: key === "title" ? "asc" : "desc" };
      }
      renderPapersPanel();
    });
  });
}

// --- Panel de detalle de paper ---

function showPaperDetail(node) {
  const paper = state.papersByUid.get(node.id);
  if (!paper) return;
  const analysis = state.analysesByUid.get(node.id);
  const content = document.getElementById("detail-content");

  const links = [];
  if (paper.doi) links.push(`<a href="https://doi.org/${paper.doi}" target="_blank">DOI</a>`);
  if (paper.arxiv_id) links.push(`<a href="https://arxiv.org/abs/${paper.arxiv_id}" target="_blank">arXiv</a>`);

  let html =
    `<h3>${escapeHtml(paper.title)}</h3>` +
    `<div class="meta">${paper.year ?? "?"}` +
    (paper.venue ? ` - ${escapeHtml(paper.venue)}` : "") +
    (paper.citation_count != null ? ` - ${paper.citation_count} citations` : "") +
    (links.length ? ` - ${links.join(" ")}` : "") +
    (paper.open_access && paper.open_access.source === "manual"
      ? ` - <span class="manual-badge">Uploaded manually</span>` : "") +
    `</div>` +
    `<div class="abstract">${escapeHtml(paper.tldr || paper.abstract || "No abstract available.")}</div>`;

  if (analysis) {
    if (analysis.contribution) {
      html += `<div class="section-label">Stated contribution</div>` +
        `<div class="abstract">${escapeHtml(analysis.contribution)}</div>`;
    }
    if (analysis.limitations.length) {
      html += `<div class="section-label">Author-stated limitations</div>`;
      for (const lim of analysis.limitations) {
        html += `<div class="lim ${lim.verified ? "" : "unverified"}">` +
          `${escapeHtml(lim.summary)}<br>` +
          `<em>"${escapeHtml(lim.source_quote)}"</em>` +
          (lim.verified ? "" : " <strong>(quote not verified against source)</strong>") +
          `</div>`;
      }
    }
    if (analysis.future_work.length) {
      html += `<div class="section-label">Stated future work</div>`;
      for (const fw of analysis.future_work) {
        html += `<div class="lim ${fw.verified ? "" : "unverified"}">` +
          `${escapeHtml(fw.summary)}</div>`;
      }
    }
  }
  content.innerHTML = html;
}

// --- Runner generico de jobs (create / analyze / gaps / expand) ---

function startJob(jobId, { onDone, stepEl } = {}) {
  jobState.id = jobId;
  jobState.stepEl = stepEl || null;
  jobState.onDone = onDone || null;
  if (stepEl) stepEl.dataset.state = "running";
  document.getElementById("job-overlay").hidden = false;
  document.getElementById("job-stage-text").textContent = "Queued...";
  pollJob(jobId);
}

async function pollJob(jobId) {
  if (jobState.id !== jobId) return;
  let job;
  try {
    job = await fetchJSON(`/runs/jobs/${jobId}`);
  } catch (err) {
    setTimeout(() => pollJob(jobId), 3000);
    return;
  }
  if (jobState.id !== jobId) return;

  if (job.status === "pending" || job.status === "running") {
    document.getElementById("job-stage-text").textContent = job.stage || "Working...";
    setTimeout(() => pollJob(jobId), 1200);
    return;
  }

  document.getElementById("job-overlay").hidden = true;
  if (job.status === "done") {
    if (jobState.stepEl) jobState.stepEl.dataset.state = "done";
    if (jobState.onDone) {
      try {
        await jobState.onDone(job);
      } catch (err) {
        showToast(`Error handling result: ${err.message}`, "error");
      }
    }
  } else if (job.status === "cancelled") {
    if (jobState.stepEl) updateStepper();
    // Capa 3 cachea cada extraccion en SQLite apenas se completa (por
    // paper+modelo): cancelar a mitad de camino no pierde lo ya pagado.
    // Las demas etapas (buscar, ampliar) solo persisten al terminar.
    const message = jobState.stepEl && jobState.stepEl.id === "step-analyze"
      ? "Cancelled. Papers already analyzed were saved — resuming will not re-pay for them."
      : "Cancelled. No run was saved for this step, but any PDFs already downloaded are cached — retrying will be faster.";
    showToast(message, "info");
  } else if (job.status === "error") {
    if (jobState.stepEl) jobState.stepEl.dataset.state = "error";
    showToast(`Failed: ${job.error || "unknown error"}`, "error");
  }
  jobState.id = null;
  jobState.stepEl = null;
  jobState.onDone = null;
}

// --- Nueva corrida ---

function setupNewRunDialog() {
  const dialog = document.getElementById("new-run-dialog");
  document.getElementById("landing-new-run-btn").addEventListener("click", () => dialog.showModal());
  document.getElementById("new-run-from-menu").addEventListener("click", () => {
    document.getElementById("run-switcher-menu").hidden = true;
    dialog.showModal();
  });
  document.getElementById("new-run-cancel-btn").addEventListener("click", () => dialog.close());
  document.getElementById("new-run-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const submitBtn = document.getElementById("run-submit");
    submitBtn.disabled = true;
    try {
      const yearFrom = document.getElementById("run-year-from").value;
      const { job_id } = await fetchJSON("/runs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          topic: document.getElementById("run-topic").value,
          limit: Number(document.getElementById("run-limit").value),
          year_from: yearFrom ? Number(yearFrom) : null,
          open_access_only: document.getElementById("run-oa-only").checked,
        }),
      });
      dialog.close();
      startJob(job_id, {
        onDone: async (job) => {
          await loadRunList();
          await loadRun(job.run_id);
          showToast(
            `Run ready: ${job.result.papers} papers, ${job.result.clusters} clusters`,
            "success"
          );
        },
      });
    } catch (err) {
      showToast(`Could not start search: ${err.message}`, "error");
    } finally {
      submitBtn.disabled = false;
    }
  });
}

// --- Ampliar corpus ---

function setupExpandDialog() {
  const dialog = document.getElementById("expand-dialog");
  document.getElementById("step-expand").addEventListener("click", () => {
    if (!state.runId) {
      showToast("Load or create a run first.", "error");
      return;
    }
    document.getElementById("expand-topic").value = "";
    dialog.showModal();
  });
  document.getElementById("expand-cancel-btn").addEventListener("click", () => dialog.close());
  document.getElementById("expand-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const submitBtn = document.getElementById("expand-submit");
    submitBtn.disabled = true;
    try {
      const { job_id } = await fetchJSON(`/runs/${state.runId}/expand`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          topic: document.getElementById("expand-topic").value,
          limit: Number(document.getElementById("expand-limit").value),
        }),
      });
      dialog.close();
      startJob(job_id, {
        onDone: async (job) => {
          await loadRun(state.runId);
          showToast(
            `Corpus expanded: +${job.result.added} new papers (${job.result.papers} total)`,
            "success"
          );
        },
      });
    } catch (err) {
      showToast(`Could not expand corpus: ${err.message}`, "error");
    } finally {
      submitBtn.disabled = false;
    }
  });
}

// --- Subir un PDF propio (papers a los que el usuario tiene acceso legitimo
// pero que no son de acceso abierto publico) ---

function setupUploadDialog() {
  const dialog = document.getElementById("upload-dialog");
  document.getElementById("step-upload").addEventListener("click", () => {
    if (!state.runId) {
      showToast("Load or create a run first.", "error");
      return;
    }
    document.getElementById("upload-form").reset();
    dialog.showModal();
  });
  document.getElementById("upload-cancel-btn").addEventListener("click", () => dialog.close());
  document.getElementById("upload-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const fileInput = document.getElementById("upload-file");
    const file = fileInput.files[0];
    if (!file) return;

    const submitBtn = document.getElementById("upload-submit");
    submitBtn.disabled = true;
    const formData = new FormData();
    formData.append("file", file);
    formData.append("title", document.getElementById("upload-title").value);
    const year = document.getElementById("upload-year").value;
    if (year) formData.append("year", year);
    const venue = document.getElementById("upload-venue").value;
    if (venue) formData.append("venue", venue);
    const doi = document.getElementById("upload-doi").value;
    if (doi) formData.append("doi", doi);
    const arxiv = document.getElementById("upload-arxiv").value;
    if (arxiv) formData.append("arxiv_id", arxiv);

    try {
      // multipart/form-data: no seteamos Content-Type a mano, el navegador
      // arma el boundary correcto a partir del FormData.
      const { job_id } = await fetchJSON(`/runs/${state.runId}/papers/upload`, {
        method: "POST",
        body: formData,
      });
      dialog.close();
      startJob(job_id, {
        onDone: async (job) => {
          await loadRun(state.runId);
          const merged = job.result.added === 0
            ? " (merged into an existing paper already in the corpus)"
            : "";
          showToast(
            `Uploaded: +${job.result.added} paper${merged} (${job.result.papers} total)`,
            "success"
          );
        },
      });
    } catch (err) {
      showToast(`Could not upload paper: ${err.message}`, "error");
    } finally {
      submitBtn.disabled = false;
    }
  });
}

// --- Verificar un vacio contra literatura externa ---

function openVerifyDialog(gap) {
  verifyGap = gap;
  verifyResults = [];
  document.getElementById("verify-gap-title").textContent = gap.title;
  document.getElementById("verify-query").value = `${gap.title}. ${gap.description}`;
  document.getElementById("verify-results").innerHTML = "";
  document.getElementById("verify-add-btn").disabled = true;
  document.getElementById("verify-selected-count").textContent = "";
  document.getElementById("verify-dialog").showModal();
}

function renderVerifyResults() {
  const resultsEl = document.getElementById("verify-results");
  resultsEl.innerHTML = "";
  if (!verifyResults.length) {
    resultsEl.innerHTML = `<p class="hint">No results found.</p>`;
    return;
  }
  verifyResults.forEach((p, i) => {
    const div = document.createElement("div");
    div.className = "verify-result";
    div.innerHTML =
      `<input type="checkbox" data-index="${i}" />` +
      `<div>` +
      `<div class="vr-title">${escapeHtml(p.title)}</div>` +
      `<div class="vr-meta">${p.year ?? "?"}${p.venue ? " · " + escapeHtml(p.venue) : ""}</div>` +
      `<div class="vr-abstract">${escapeHtml(p.tldr || p.abstract || "")}</div>` +
      `</div>`;
    resultsEl.appendChild(div);
  });
  resultsEl.querySelectorAll("input[type=checkbox]").forEach((cb) => {
    cb.addEventListener("change", updateVerifySelectedCount);
  });
  updateVerifySelectedCount();
}

function updateVerifySelectedCount() {
  const n = document.querySelectorAll(".verify-result input[type=checkbox]:checked").length;
  document.getElementById("verify-selected-count").textContent = n ? `${n} selected` : "";
  document.getElementById("verify-add-btn").disabled = n === 0;
}

function setupVerifyDialog() {
  const dialog = document.getElementById("verify-dialog");
  document.getElementById("verify-close-btn").addEventListener("click", () => dialog.close());
  document.getElementById("verify-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const query = document.getElementById("verify-query").value.trim();
    if (!query) return;
    const resultsEl = document.getElementById("verify-results");
    resultsEl.innerHTML = `<p class="hint">Searching...</p>`;
    try {
      verifyResults = await fetchJSON("/search/quick", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ topic: query, limit: 20 }),
      });
    } catch (err) {
      resultsEl.innerHTML = "";
      showToast(`Search failed: ${err.message}`, "error");
      return;
    }
    renderVerifyResults();
  });
  document.getElementById("verify-add-btn").addEventListener("click", async () => {
    const checked = [...document.querySelectorAll(".verify-result input[type=checkbox]:checked")]
      .map((cb) => verifyResults[Number(cb.dataset.index)]);
    if (!checked.length) return;
    const addBtn = document.getElementById("verify-add-btn");
    addBtn.disabled = true;
    try {
      const { job_id } = await fetchJSON(`/runs/${state.runId}/expand`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ external_papers: checked }),
      });
      dialog.close();
      startJob(job_id, {
        onDone: async (job) => {
          await loadRun(state.runId);
          showToast(`Added ${job.result.added} paper(s) to the corpus`, "success");
        },
      });
    } catch (err) {
      showToast(`Could not add papers: ${err.message}`, "error");
      addBtn.disabled = false;
    }
  });
}

// --- Dialogo de confirmacion (reemplaza confirm() nativo del navegador) ---

function openEstimateDialog(message) {
  const dialog = document.getElementById("estimate-dialog");
  document.getElementById("estimate-body").textContent = message;
  dialog.showModal();
  return new Promise((resolve) => {
    const cancelBtn = document.getElementById("estimate-cancel-btn");
    const confirmBtn = document.getElementById("estimate-confirm-btn");
    const cleanup = (result) => {
      cancelBtn.removeEventListener("click", onCancel);
      confirmBtn.removeEventListener("click", onConfirm);
      dialog.removeEventListener("close", onClose);
      dialog.close();
      resolve(result);
    };
    const onCancel = () => cleanup(false);
    const onConfirm = () => cleanup(true);
    const onClose = () => resolve(false);
    cancelBtn.addEventListener("click", onCancel);
    confirmBtn.addEventListener("click", onConfirm);
    dialog.addEventListener("close", onClose, { once: true });
  });
}

// --- Capa 3 / Capa 5 desde el stepper ---

function setupStepper() {
  document.getElementById("step-analyze").addEventListener("click", async () => {
    const stepEl = document.getElementById("step-analyze");
    if (!state.runId || stepEl.dataset.state === "running") return;
    let estimate;
    try {
      estimate = await fetchJSON(`/runs/${state.runId}/analyze/estimate`);
    } catch (err) {
      showToast(`Could not estimate cost: ${err.message}`, "error");
      return;
    }
    const costLine = estimate.backend === "ollama"
      ? `Local model (${estimate.model}), no API cost.`
      : `Estimated cost: ~$${estimate.cost_usd_est} USD (${estimate.model}).`;
    const confirmed = await openEstimateDialog(`Analyze ${estimate.papers} papers? ${costLine}`);
    if (!confirmed) return;
    try {
      const { job_id } = await fetchJSON(`/runs/${state.runId}/analyze`, { method: "POST" });
      startJob(job_id, {
        stepEl,
        onDone: async (job) => {
          const analyses = await fetchJSON(`/runs/${state.runId}/analyses`).catch(() => []);
          state.analysesByUid = new Map(analyses.map((a) => [a.uid, a]));
          updateStepper();
          updateHeaderStats();
          showToast(
            `Analyzed ${job.result.analyzed} papers (${job.result.with_limitations} with limitations)`,
            "success"
          );
        },
      });
    } catch (err) {
      showToast(`Could not start analysis: ${err.message}`, "error");
    }
  });

  document.getElementById("step-gaps").addEventListener("click", async () => {
    const stepEl = document.getElementById("step-gaps");
    if (!state.runId || stepEl.dataset.state === "running") return;
    try {
      const { job_id } = await fetchJSON(`/runs/${state.runId}/gaps`, { method: "POST" });
      startJob(job_id, {
        stepEl,
        onDone: async (job) => {
          state.gaps = await fetchJSON(`/runs/${state.runId}/gaps`).catch(() => []);
          renderGapsPanel();
          updateHeaderStats();
          updateStepper();
          showToast(`Detected ${job.result.gaps} candidate gaps`, "success");
        },
      });
    } catch (err) {
      showToast(`Could not detect gaps: ${err.message}`, "error");
    }
  });

  document.getElementById("job-cancel-btn").addEventListener("click", async () => {
    if (!jobState.id) return;
    try {
      await fetchJSON(`/runs/jobs/${jobState.id}/cancel`, { method: "POST" });
      document.getElementById("job-stage-text").textContent = "Cancelling...";
    } catch (err) {
      console.error(err);
    }
  });
}

// --- Tabs, run switcher, node search, toolbar ---

function setupTabs() {
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab-btn").forEach((b) => {
        b.classList.remove("active");
        b.setAttribute("aria-selected", "false");
      });
      document.querySelectorAll(".tab-content").forEach((c) => c.classList.remove("active"));
      btn.classList.add("active");
      btn.setAttribute("aria-selected", "true");
      document.querySelector(`.tab-content[data-tab-content="${btn.dataset.tab}"]`).classList.add("active");
    });
  });
}

function setupRunSwitcher() {
  const btn = document.getElementById("run-switcher-btn");
  const menu = document.getElementById("run-switcher-menu");
  btn.addEventListener("click", (event) => {
    event.stopPropagation();
    menu.hidden = !menu.hidden;
  });
  document.addEventListener("click", (event) => {
    if (!menu.hidden && !menu.contains(event.target) && event.target !== btn) {
      menu.hidden = true;
    }
  });
  document.getElementById("run-search-input").addEventListener("input", renderRunListMenu);
}

function setupNodeSearch() {
  const input = document.getElementById("node-search-input");
  const results = document.getElementById("node-search-results");
  input.addEventListener("input", () => {
    const q = input.value.trim().toLowerCase();
    results.innerHTML = "";
    if (!q) {
      results.hidden = true;
      return;
    }
    const matches = [...state.papersByUid.values()]
      .filter((p) => p.title.toLowerCase().includes(q))
      .slice(0, 8);
    if (!matches.length) {
      results.hidden = true;
      return;
    }
    for (const p of matches) {
      const div = document.createElement("div");
      div.className = "dropdown-item";
      div.innerHTML =
        `<span class="item-title">${escapeHtml(p.title)}</span>` +
        `<span class="item-meta">${p.year ?? "?"}</span>`;
      div.addEventListener("click", () => {
        selectNode(p.uid, { center: true });
        results.hidden = true;
        input.value = "";
      });
      results.appendChild(div);
    }
    results.hidden = false;
  });
  document.addEventListener("click", (event) => {
    if (!results.contains(event.target) && event.target !== input) results.hidden = true;
  });
}

function setupExportReport() {
  document.getElementById("export-report-btn").addEventListener("click", () => {
    if (!state.runId) return;
    // Descarga directa: el endpoint devuelve Content-Disposition: attachment,
    // asi que una navegacion simple dispara el dialogo de guardar sin salir
    // de la SPA (no hay <a download> cross-origin ni bloqueo de popup).
    window.location.href = `/runs/${state.runId}/report`;
  });
}

function setupGraphToolbar() {
  document.getElementById("fit-view-btn").addEventListener("click", () => graph.zoomToFit(400, 60));
  document.getElementById("toggle-similarity").addEventListener("change", (event) => {
    state.showSimilarity = event.target.checked;
    const { nodes } = graph.graphData();
    graph.graphData({ nodes, links: visibleLinks() });
  });
  document.getElementById("toggle-labels").addEventListener("change", (event) => {
    state.showLabels = event.target.checked;
    forceRedraw();
  });
}

// --- Inicializacion ---

setupNewRunDialog();
setupExpandDialog();
setupUploadDialog();
setupVerifyDialog();
setupStepper();
setupTabs();
setupRunSwitcher();
setupNodeSearch();
setupPapersPanelControls();
setupGraphToolbar();
setupExportReport();

window.addEventListener("resize", () => {
  graph.width(graphElem.clientWidth).height(graphElem.clientHeight);
});

showLanding();
loadRunList().catch((err) => showToast(`Could not load runs: ${err.message}`, "error"));
graph.width(graphElem.clientWidth).height(graphElem.clientHeight);
