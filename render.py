"""Markdown rendering for the SOP and the run report."""
from __future__ import annotations

QUICK_CARD_CHAPTERS = ("ch04", "ch05")


def _cite(ids: list[str]) -> str:
    return " " + " ".join(f"[{c}]" for c in ids) if ids else ""


def render_markdown(doc: dict) -> str:
    out: list[str] = [
        f"# {doc['title']}",
        "",
        f"**Organisation:** {doc['organisation']}  ",
        f"**Sources verified on:** {doc['sources_verified_on']}  ",
        "**Status:** Generated draft. Must be reviewed and approved by a qualified mental health professional "
        "and the institution's legal adviser before use.",
        "",
        "> **If someone is in immediate danger, call 112. For mental health support at any time, call "
        "Tele-MANAS on 14416 or 1-800-891-4416.**",
        "",
    ]
    if doc.get("executive_summary"):
        out += ["## Executive summary", "", doc["executive_summary"], ""]

    out += ["## Contents", ""]
    for i, ch in enumerate(doc["chapters"], 1):
        out.append(f"{i}. {ch['title']}")
    out.append("")

    quick = [c for c in doc["chapters"] if c["chapter_id"] in QUICK_CARD_CHAPTERS]
    if quick:
        out += ["## Quick-reference card (print and display)", ""]
        out += ["| Who | Does what | When |", "|---|---|---|"]
        for ch in quick:
            for sec in ch["sections"]:
                for st in sec.get("steps", []):
                    out.append(f"| {st['owner']} | {st['action']} | {st.get('timeframe', '')} |")
        out.append("")

    for i, ch in enumerate(doc["chapters"], 1):
        out += [f"## {i}. {ch['title']}", ""]
        for j, sec in enumerate(ch["sections"], 1):
            out += [f"### {i}.{j} {sec['heading']}", "", sec["text"] + _cite(sec.get("citations", [])), ""]
            steps = sec.get("steps", [])
            if steps:
                out += ["| Owner | Action | Timeframe |", "|---|---|---|"]
                for st in steps:
                    out.append(f"| {st['owner']} | {st['action']} | {st.get('timeframe', '')} |")
                out.append("")

    out += ["## References", ""]
    for ref in doc.get("references", []):
        out.append(f"- **[{ref['id']}]** {ref['reference']}")
    out.append("")
    return "\n".join(out)


def render_report_markdown(report: dict) -> str:
    out = [
        "# Run report",
        "",
        f"- Provider: `{report['provider']}`",
        f"- Generated (UTC): {report['generated_at_utc']}",
        f"- Document score: **{report['document_score']} / 100** (pass threshold {report['pass_threshold']})",
        f"- All chapters passed: **{report['all_passed']}**",
        f"- LLM calls: {report['llm_calls']} | Duration: {report['duration_s']} s",
        "",
        "| Chapter | Status | Revisions | Score | Coverage | Citations | Actionability | Safety | Clarity |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for ch in report["chapters"]:
        fs = ch["final_score"] or {"score": "-", "breakdown": {}}
        b = fs.get("breakdown", {})
        out.append(
            f"| {ch['chapter_id']} {ch['title']} | {ch['status']} | {ch['revisions']} | {fs['score']} | "
            f"{b.get('coverage', '-')} | {b.get('citations', '-')} | {b.get('actionability', '-')} | "
            f"{b.get('safety', '-')} | {b.get('clarity', '-')} |"
        )
    out += ["", "## Review trail", ""]
    for ch in report["chapters"]:
        for att in ch["attempts"]:
            out.append(f"**{ch['chapter_id']} attempt {att['attempt']}** - score {att['score']['score']}, "
                       f"passed {att['score']['passed']}")
            for iss in att["issues"]:
                flag = "BLOCKING" if iss["blocking"] else "note"
                out.append(f"  - [{flag}] {iss['code']}: {iss['message']}")
        if ch.get("error"):
            out.append(f"  - ERROR: {ch['error']}")
    out.append("")
    return "\n".join(out)
