"""Source registry and deterministic retrieval.

The registry is a curated list of authoritative sources (statutes, court
directions, government publications, WHO guidance). Retrieval is deliberately
deterministic: the drafter only ever sees sources from this registry, so it
cannot invent a citation that reviewers cannot check.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .config import sources_data



@dataclass(frozen=True)
class Source:
    id: str
    title: str
    issuer: str
    type: str
    date: str
    provision: str
    url: str
    summary: str
    tags: tuple[str, ...]
    in_force: str | None = None

    def reference(self) -> str:
        """Human-readable reference: issuer, title, date, provision, URL."""
        when = self.date if not self.in_force else f"{self.date} (in force {self.in_force})"
        return f"{self.issuer}. {self.title}. {when}. {self.provision}. {self.url}"


class Registry:
    def __init__(self, data: dict | None = None):
        data = data or sources_data()
        self.version = data.get("registry_version", "unknown")
        self._by_id: dict[str, Source] = {}
        for raw in data["sources"]:
            src = Source(
                id=raw["id"],
                title=raw["title"],
                issuer=raw["issuer"],
                type=raw["type"],
                date=raw["date"],
                provision=raw["provision"],
                url=raw["url"],
                summary=raw["summary"],
                tags=tuple(raw.get("tags", [])),
                in_force=raw.get("in_force"),
            )
            if src.id in self._by_id:
                raise ValueError(f"Duplicate source id {src.id}")
            self._by_id[src.id] = src

    def __contains__(self, source_id: str) -> bool:
        return source_id in self._by_id

    def __len__(self) -> int:
        return len(self._by_id)

    def get(self, source_id: str) -> Source:
        return self._by_id[source_id]

    def all(self) -> list[Source]:
        return list(self._by_id.values())

    def retrieve(self, chapter: dict, k: int = 6) -> list[Source]:
        """Required sources first, then the best tag/keyword matches, up to k extra."""
        chosen: list[Source] = [self._by_id[s] for s in chapter.get("required_sources", [])]
        wanted_tags = set(chapter.get("source_tags", []))
        words = set(re.findall(r"[a-z]{4,}", (chapter["title"] + " " + chapter["objective"]).lower()))

        def score(src: Source) -> tuple[int, str]:
            tag_hits = len(wanted_tags.intersection(src.tags))
            text = (src.summary + " " + src.provision).lower()
            word_hits = sum(1 for w in words if w in text)
            return (tag_hits * 3 + word_hits, src.id)

        extras = sorted(
            (s for s in self._by_id.values() if s not in chosen),
            key=lambda s: (-score(s)[0], s.id),
        )
        for src in extras:
            if len(chosen) >= len(chapter.get("required_sources", [])) + k:
                break
            if score(src)[0] > 0:
                chosen.append(src)
        return chosen
