"""Capa de reporte: serializa una corrida a un Markdown exportable.

v1 del "export" (ver docs/product-audit.md): un reporte narrativo pensado
para pegar en un borrador de paper/propuesta o mandarselo a un coautor,
no una estructura pensada para importar en otra herramienta (eso queda
para BibTeX/RIS como export estructurado, todavia sin implementar). El
estado de cada vacio (unresolved_in_corpus / possibly_addressed) y sus
caveats se preservan tal cual: el reporte no debe sonar mas seguro de lo
que el sistema puede afirmar (ver docs/design-decisions.md #3).
"""

from __future__ import annotations

import time

from backend.gaps.schema import CandidateGap
from backend.models import Paper, PaperGraph

SCOPE_NOTE = (
    'Gap status reflects only the corpus analyzed in this run. A gap marked '
    '"unresolved in corpus" may already be addressed by work outside this '
    "corpus; check each gap's caveats, and use litgap's \"Verify in "
    'literature" before citing this as a claim about the field.'
)


def _paper_ref(paper: Paper | None, uid: str) -> str:
    if paper is None:
        return uid
    bits = [paper.title]
    meta = []
    if paper.year:
        meta.append(str(paper.year))
    if paper.doi:
        meta.append(f"doi:{paper.doi}")
    elif paper.arxiv_id:
        meta.append(f"arXiv:{paper.arxiv_id}")
    if meta:
        bits.append(f"({', '.join(meta)})")
    return " ".join(bits)


def build_markdown_report(
    run_id: str,
    topic: str,
    graph: PaperGraph,
    analyses: list,
    gaps: list[CandidateGap],
) -> str:
    papers_by_uid = {p.uid: p for p in graph.papers}
    n_papers = len(graph.papers)
    n_oa = sum(1 for p in graph.papers if p.open_access.is_oa)
    n_clusters = len(set(graph.clusters.values()))
    n_analyzed = len(analyses)
    verified_rates = [a.verification_rate for a in analyses if a.limitations or a.future_work]
    mean_verified = (sum(verified_rates) / len(verified_rates)) if verified_rates else None

    unresolved = [g for g in gaps if g.status == "unresolved_in_corpus"]
    addressed = [g for g in gaps if g.status == "possibly_addressed"]

    lines: list[str] = []
    lines.append(f"# Research gap report — {topic}")
    lines.append("")
    lines.append(f"- **Run:** `{run_id}`")
    lines.append(f"- **Generated:** {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())}")
    oa_pct = round(100 * n_oa / n_papers) if n_papers else 0
    lines.append(
        f"- **Corpus:** {n_papers} papers, {n_oa} with an open-access PDF "
        f"({oa_pct}%; the rest participate via title/abstract only), {n_clusters} clusters"
    )
    analyzed_line = f"- **Analyzed (layer 3):** {n_analyzed} papers"
    if mean_verified is not None:
        analyzed_line += f", {round(100 * mean_verified)}% of extracted quotes mechanically verified against source"
    lines.append(analyzed_line)
    lines.append(
        f"- **Gaps detected:** {len(gaps)} "
        f"({len(unresolved)} unresolved in corpus, {len(addressed)} possibly addressed)"
    )
    lines.append("")
    lines.append(f"> {SCOPE_NOTE}")
    lines.append("")

    if not gaps:
        lines.append("No candidate gaps have been detected for this run yet.")
    else:
        lines.append("## Candidate gaps")
        for i, gap in enumerate(gaps, 1):
            status_label = (
                "UNRESOLVED IN CORPUS" if gap.status == "unresolved_in_corpus" else "POSSIBLY ADDRESSED"
            )
            lines.append("")
            lines.append(f"### {i}. {gap.title}")
            lines.append("")
            lines.append(
                f"**Status:** {status_label} · **Support:** {gap.support_count} papers · "
                f"**Cluster:** {gap.cluster_id}"
            )
            lines.append("")
            lines.append(gap.description)
            if gap.evidence:
                lines.append("")
                lines.append("**Evidence:**")
                for ev in gap.evidence:
                    quote = ev.quote.replace("\n", " ").strip()
                    lines.append(f'- "{quote}" — {_paper_ref(papers_by_uid.get(ev.uid), ev.uid)}')
            if gap.resolution:
                lines.append("")
                lines.append("**Possible resolvers** (papers already in this corpus that may address it):")
                for r in gap.resolution:
                    lines.append(f"- {_paper_ref(papers_by_uid.get(r.uid), r.uid)}: {r.rationale}")
            if gap.caveats:
                lines.append("")
                lines.append("**Caveats:**")
                for c in gap.caveats:
                    lines.append(f"- {c}")

    lines.append("")
    lines.append("## Corpus")
    lines.append("")
    lines.append("| Title | Year | Venue | Citations | OA |")
    lines.append("|---|---|---|---|---|")
    for p in sorted(graph.papers, key=lambda p: -(p.citation_count or 0)):
        oa = "yes" if p.open_access.is_oa else ""
        venue = (p.venue or "").replace("|", "/")
        title = p.title.replace("|", "/")
        citations = p.citation_count if p.citation_count is not None else "?"
        lines.append(f"| {title} | {p.year or '?'} | {venue} | {citations} | {oa} |")

    lines.append("")
    lines.append("---")
    lines.append(
        "*Generated by litgap — the LLM proposes, the code verifies. "
        "See docs/design-decisions.md in the project repository for the "
        "methodology behind gap detection.*"
    )
    return "\n".join(lines)
