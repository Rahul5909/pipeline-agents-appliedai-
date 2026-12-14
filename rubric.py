"""Deterministic rubric scoring (see data/rubric.json for the human-readable version)."""
from __future__ import annotations

import re

from .agents.reviewers import LEGAL_CLAIM_RE, Issue
from .config import rubric_spec
from .sources import Registry

PLACEHOLDER_RE = re.compile(r"\b(TODO|TBD|lorem ipsum|XXX)\b|\[insert[^\]]*\]", re.IGNORECASE)


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s]


def score_chapter(draft: dict, chapter: dict, registry: Registry, issues: list[Issue]) -> dict:
    spec = {c["key"]: c["weight"] for c in rubric_spec()["criteria"]}
    sections = [s for s in draft.get("sections", []) if isinstance(s, dict)]
    required = chapter["required_elements"]

    # Coverage
    present = {s.get("element") for s in sections}
    coverage = spec["coverage"] * (sum(1 for e in required if e in present) / len(required))

    # Citations
    all_cites = [c for s in sections for c in (s.get("citations") or [])]
    valid_part = 10.0 if all(c in registry for c in all_cites) else 10.0 * (
        sum(1 for c in all_cites if c in registry) / max(1, len(all_cites))
    )
    req = chapter["required_sources"]
    req_part = 10.0 * (sum(1 for r in req if r in set(all_cites)) / max(1, len(req)))
    legal_secs = [s for s in sections if LEGAL_CLAIM_RE.search(str(s.get("text", "")))]
    legal_part = 5.0 * (
        sum(1 for s in legal_secs if s.get("citations")) / len(legal_secs) if legal_secs else 1.0
    )
    citations = valid_part + req_part + legal_part

    # Actionability
    with_step = sum(
        1
        for s in sections
        if any(isinstance(st, dict) and st.get("owner") and st.get("action") for st in s.get("steps", []))
    )
    steps = [st for s in sections for st in s.get("steps", []) if isinstance(st, dict)]
    timed = sum(1 for st in steps if str(st.get("timeframe", "")).strip())
    actionability = 12.0 * (with_step / max(1, len(sections))) + 3.0 * (timed / max(1, len(steps)))

    # Safety
    safety_codes = {"harmful_content", "stigmatising_language", "secrecy_promise"}
    safety_hits = sum(1 for i in issues if i.code in safety_codes)
    safety = spec["safety"] - 5.0 * safety_hits
    if any(i.code in ("missing_emergency_number", "missing_helpline") for i in issues):
        safety -= 5.0
    safety = max(0.0, safety)

    # Clarity
    sents = [s for sec in sections for s in _sentences(str(sec.get("text", "")))]
    mean_len = sum(len(s.split()) for s in sents) / max(1, len(sents))
    length_part = 6.0 if mean_len <= 25 else max(0.0, 6.0 * (40 - mean_len) / 15)
    joined = " ".join(str(s.get("text", "")) + " " + str(s.get("heading", "")) for s in sections)
    placeholder_part = 0.0 if PLACEHOLDER_RE.search(joined) else 5.0
    complete_part = 4.0 * (
        sum(1 for s in sections if str(s.get("heading", "")).strip() and str(s.get("text", "")).strip())
        / max(1, len(sections))
    )
    clarity = length_part + placeholder_part + complete_part

    breakdown = {
        "coverage": round(coverage, 1),
        "citations": round(citations, 1),
        "actionability": round(actionability, 1),
        "safety": round(safety, 1),
        "clarity": round(clarity, 1),
    }
    total = round(sum(breakdown.values()), 1)
    blocking = [i.code for i in issues if i.blocking]
    passed = total >= rubric_spec()["pass_threshold"] and not blocking
    return {
        "score": total,
        "breakdown": breakdown,
        "mean_sentence_words": round(mean_len, 1),
        "blocking_issues": sorted(set(blocking)),
        "passed": passed,
    }
