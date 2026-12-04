"""Remembers how far each source has been processed, so the next run only asks for newer items.

The watermark is the publication date of the last item processed without error, plus the ids
already handled on that date (several documents share a publication date). The app also skips
unchanged text by itself, so re-sending an item is harmless; the watermark just avoids
re-downloading it.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path


@dataclass
class SourceState:
    last_published: date | None = None
    seen_on_last_date: set[str] = field(default_factory=set)

    def already_done(self, published: date, external_id: str) -> bool:
        if self.last_published is None:
            return False
        if published < self.last_published:
            return True
        return published == self.last_published and external_id in self.seen_on_last_date

    def advance(self, published: date, external_id: str) -> None:
        if self.last_published is None or published > self.last_published:
            self.last_published = published
            self.seen_on_last_date = {external_id}
        elif published == self.last_published:
            self.seen_on_last_date.add(external_id)


class StateStore:
    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def _path(self, source: str) -> Path:
        return self.directory / f"{source}.json"

    def load(self, source: str) -> SourceState:
        path = self._path(source)
        if not path.exists():
            return SourceState()
        data = json.loads(path.read_text(encoding="utf-8"))
        last = data.get("last_published")
        return SourceState(
            last_published=date.fromisoformat(last) if last else None,
            seen_on_last_date=set(data.get("seen_on_last_date", [])),
        )

    def save(self, source: str, state: SourceState) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        data = {
            "last_published": state.last_published.isoformat() if state.last_published else None,
            "seen_on_last_date": sorted(state.seen_on_last_date),
        }
        # Write to a temporary file first so a crash never leaves a half-written state file.
        tmp = self._path(source).with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        tmp.replace(self._path(source))
