"""Orchestrator: plan -> retrieve -> draft -> review -> score -> revise -> assemble."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .agents import (
    AgentError,
    CallLog,
    ComplianceReviewer,
    DrafterAgent,
    EditorAgent,
    PlannerAgent,
    SafetyReviewer,
)
from .config import chapters_spec, rubric_spec
from .providers import LLMProvider
from .render import render_markdown, render_report_markdown
from .rubric import score_chapter
from .sources import Registry


@dataclass
class ChapterResult:
    chapter_id: str
    title: str
    final_draft: dict | None
    attempts: list[dict] = field(default_factory=list)
    status: str = "pending"  # passed | failed | error
    error: str | None = None

    @property
    def final_score(self) -> dict | None:
        return self.attempts[-1]["score"] if self.attempts else None


@dataclass
class RunResult:
    document: dict
    report: dict
    out_dir: Path | None


def review_chapter(draft: dict, chapter: dict, registry: Registry) -> tuple[list, dict]:
    issues = ComplianceReviewer(registry).review(draft, chapter) + SafetyReviewer().review(draft, chapter)
    return issues, score_chapter(draft, chapter, registry, issues)


def run_pipeline(
    provider: LLMProvider,
    org: str = "Example Institute of Technology (synthetic)",
    chapter_ids: list[str] | None = None,
    max_revisions: int = 2,
    out_dir: str | Path | None = "out",
    verbose: bool = True,
) -> RunResult:
    started = time.perf_counter()
    registry = Registry()
    all_chapters = chapters_spec()["chapters"]
    chapters = [c for c in all_chapters if not chapter_ids or c["id"] in chapter_ids]
    if not chapters:
        raise ValueError(f"No chapters match {chapter_ids}")

    log = CallLog()
    say = print if verbose else (lambda *a, **k: None)
    say(f"[plan] provider={provider.describe()} chapters={len(chapters)} max_revisions={max_revisions}")

    briefs = PlannerAgent(provider, log).plan(chapters, org)
    drafter = DrafterAgent(provider, log)
    results: list[ChapterResult] = []

    for ch in chapters:
        res = ChapterResult(chapter_id=ch["id"], title=ch["title"], final_draft=None)
        sources = registry.retrieve(ch)
        feedback: list[str] | None = None
        previous: dict | None = None
        for attempt in range(max_revisions + 1):
            try:
                draft = drafter.draft(ch, briefs[ch["id"]], sources, org, attempt, feedback, previous)
            except AgentError as exc:
                res.status, res.error = "error", str(exc)
                say(f"[{ch['id']}] attempt {attempt}: ERROR {exc}")
                break
            issues, score = review_chapter(draft, ch, registry)
            res.attempts.append(
                {"attempt": attempt, "score": score, "issues": [i.to_dict() for i in issues]}
            )
            res.final_draft = draft
            say(
                f"[{ch['id']}] attempt {attempt}: score={score['score']} "
                f"passed={score['passed']} issues={len(issues)}"
            )
            if score["passed"]:
                res.status = "passed"
                break
            feedback = [i.message for i in issues]
            previous = draft
        else:
            res.status = "failed"
        if res.status == "pending":
            res.status = "failed"
        results.append(res)

    drafted = [r.final_draft for r in results if r.final_draft]
    try:
        summary = EditorAgent(provider, log).summarise(drafted, org) if drafted else ""
    except AgentError as exc:
        summary = ""
        say(f"[editor] ERROR {exc}")

    cited_ids = sorted({c for d in drafted for s in d["sections"] for c in s.get("citations", [])})
    document = {
        "title": "Mental Wellness Crisis Response - Standard Operating Procedure",
        "organisation": org,
        "sources_verified_on": registry.version,
        "executive_summary": summary,
        "chapters": drafted,
        "references": [
            {
                "id": cid,
                "reference": registry.get(cid).reference(),
                "url": registry.get(cid).url,
            }
            for cid in cited_ids
            if cid in registry
        ],
    }

    scores = [r.final_score["score"] for r in results if r.final_score]
    report = {
        "pipeline_version": __version__,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "provider": provider.describe(),
        "organisation": org,
        "pass_threshold": rubric_spec()["pass_threshold"],
        "document_score": round(sum(scores) / len(scores), 1) if scores else 0.0,
        "all_passed": all(r.status == "passed" for r in results),
        "duration_s": round(time.perf_counter() - started, 2),
        "chapters": [
            {
                "chapter_id": r.chapter_id,
                "title": r.title,
                "status": r.status,
                "error": r.error,
                "revisions": max(0, len(r.attempts) - 1),
                "final_score": r.final_score,
                "attempts": r.attempts,
            }
            for r in results
        ],
        "llm_calls": len(log.entries),
    }

    out_path: Path | None = None
    if out_dir is not None:
        out_path = Path(out_dir)
        out_path.mkdir(parents=True, exist_ok=True)
        (out_path / "sop.json").write_text(json.dumps(document, indent=2, ensure_ascii=False), encoding="utf-8")
        (out_path / "sop.md").write_text(render_markdown(document), encoding="utf-8")
        (out_path / "run_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        (out_path / "run_report.md").write_text(render_report_markdown(report), encoding="utf-8")
        with open(out_path / "llm_calls.jsonl", "w", encoding="utf-8") as fh:
            for entry in log.entries:
                fh.write(json.dumps(entry) + "\n")
        say(f"[done] document_score={report['document_score']} all_passed={report['all_passed']} -> {out_path}/")

    return RunResult(document=document, report=report, out_dir=out_path)
