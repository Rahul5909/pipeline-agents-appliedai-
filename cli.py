"""Command-line interface.

    python -m sop_pipeline run                      # full run, mock provider (default)
    python -m sop_pipeline run --provider openai --model gpt-4o-mini
    python -m sop_pipeline run --chapters ch04,ch05 --out out/emergency
    python -m sop_pipeline chapters                 # show the chapter plan
    python -m sop_pipeline sources [--check]        # list / integrity-check the source registry
    python -m sop_pipeline validate out/sop.json    # re-review a generated SOP (exit 1 on failure)
"""
from __future__ import annotations

import argparse
import json
import sys

from .config import chapter_by_id, chapters_spec
from .pipeline import review_chapter, run_pipeline
from .providers import PROVIDERS, ProviderError, get_provider
from .sources import Registry


def _cmd_run(args: argparse.Namespace) -> int:
    try:
        provider = get_provider(args.provider, args.model, args.temperature)
    except ProviderError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    chapter_ids = [c.strip() for c in args.chapters.split(",")] if args.chapters else None
    result = run_pipeline(
        provider,
        org=args.org,
        chapter_ids=chapter_ids,
        max_revisions=args.max_revisions,
        out_dir=args.out,
        verbose=not args.quiet,
    )
    return 0 if result.report["all_passed"] else 1


def _cmd_chapters(_: argparse.Namespace) -> int:
    for ch in chapters_spec()["chapters"]:
        flag = " [emergency]" if ch.get("emergency_chapter") else ""
        print(f"{ch['id']}  {ch['title']}{flag}")
        print(f"      elements: {', '.join(ch['required_elements'])}")
        print(f"      must cite: {', '.join(ch['required_sources'])}")
    return 0


def _cmd_sources(args: argparse.Namespace) -> int:
    reg = Registry()
    if args.check:
        problems = []
        for ch in chapters_spec()["chapters"]:
            for sid in ch["required_sources"]:
                if sid not in reg:
                    problems.append(f"{ch['id']} requires unknown source {sid}")
        for src in reg.all():
            if not src.url.startswith("https://"):
                problems.append(f"{src.id} url is not https")
        if problems:
            print("\n".join(problems))
            return 1
        print(f"OK: {len(reg)} sources, all chapter requirements resolve (registry {reg.version}).")
        return 0
    for src in reg.all():
        print(f"[{src.id}] {src.reference()}")
    return 0


def _cmd_validate(args: argparse.Namespace) -> int:
    with open(args.path, encoding="utf-8") as fh:
        doc = json.load(fh)
    reg = Registry()
    ok = True
    for draft in doc.get("chapters", []):
        ch = chapter_by_id(draft["chapter_id"])
        issues, score = review_chapter(draft, ch, reg)
        status = "PASS" if score["passed"] else "FAIL"
        ok &= score["passed"]
        print(f"{status} {ch['id']} {ch['title']}: {score['score']} {score['breakdown']}")
        for i in issues:
            print(f"     - {'BLOCKING ' if i.blocking else ''}{i.code}: {i.message}")
    return 0 if ok else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="sop_pipeline", description="Mental Wellness Crisis Response SOP pipeline")
    sub = p.add_subparsers(dest="command", required=True)

    r = sub.add_parser("run", help="generate the SOP")
    r.add_argument("--provider", default="mock", choices=PROVIDERS + ("ollama",), help="LLM provider (default: mock)")
    r.add_argument("--model", default=None, help="model name for real providers")
    r.add_argument("--temperature", type=float, default=0.2)
    r.add_argument("--org", default="Example Institute of Technology (synthetic)", help="organisation name")
    r.add_argument("--chapters", default=None, help="comma-separated chapter ids, e.g. ch04,ch05")
    r.add_argument("--max-revisions", type=int, default=2, help="revision rounds per chapter (default 2)")
    r.add_argument("--out", default="out", help="output folder (default: out)")
    r.add_argument("--quiet", action="store_true")
    r.set_defaults(func=_cmd_run)

    sub.add_parser("chapters", help="show the chapter plan").set_defaults(func=_cmd_chapters)

    s = sub.add_parser("sources", help="list the source registry")
    s.add_argument("--check", action="store_true", help="integrity check only")
    s.set_defaults(func=_cmd_sources)

    v = sub.add_parser("validate", help="re-review a generated sop.json")
    v.add_argument("path")
    v.set_defaults(func=_cmd_validate)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)
