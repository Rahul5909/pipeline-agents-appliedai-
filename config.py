"""Paths and loaders for the packaged data files."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

DATA_DIR = Path(__file__).parent / "data"


def _load(name: str) -> dict:
    with open(DATA_DIR / name, encoding="utf-8") as fh:
        return json.load(fh)


@lru_cache(maxsize=None)
def chapters_spec() -> dict:
    return _load("chapters.json")


@lru_cache(maxsize=None)
def rubric_spec() -> dict:
    return _load("rubric.json")


@lru_cache(maxsize=None)
def sources_data() -> dict:
    return _load("sources.json")


@lru_cache(maxsize=None)
def mock_content() -> dict:
    return _load("mock_content.json")


@lru_cache(maxsize=None)
def draft_schema() -> dict:
    return _load("chapter_draft.schema.json")


def chapter_by_id(chapter_id: str) -> dict:
    for ch in chapters_spec()["chapters"]:
        if ch["id"] == chapter_id:
            return ch
    raise KeyError(f"Unknown chapter id: {chapter_id}")
