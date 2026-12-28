"""Библиотека конфигураций: именованные заметки, каждая хранится отдельным JSON-файлом.

Заметка содержит полный набор значений формы, название, время изменения
и путь к исходному файлу (если конфиг был открыт из файла).
Каталог по умолчанию: ~/.local/share/nixconfig-studio/notes
"""
from __future__ import annotations

import copy
import json
import os
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from nix_generator import NixRaw
from schema import OPTIONS_BY_KEY, default_values


@dataclass
class Note:
    id: str
    title: str
    values: dict[str, Any]
    updated: float = 0.0
    source: str = ""
    extras: dict[str, Any] = field(default_factory=dict)
    source_text: str = ""


def default_root() -> Path:
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "nixconfig-studio" / "notes"


def _encode(value: Any) -> Any:
    """JSON-safe form: NixRaw becomes {"$raw": ...} so it survives a round trip."""
    if isinstance(value, NixRaw):
        return {"$raw": str(value)}
    if isinstance(value, list):
        return [_encode(v) for v in value]
    return value


def _decode(value: Any) -> Any:
    if isinstance(value, dict) and "$raw" in value:
        return NixRaw(str(value["$raw"]))
    if isinstance(value, list):
        return [_decode(v) for v in value]
    return value


def _merged(values: Any) -> dict[str, Any]:
    """Значения по умолчанию, перекрытые известными ключами из файла."""
    result = default_values()
    if isinstance(values, dict):
        for key, value in values.items():
            if key in OPTIONS_BY_KEY:
                result[key] = copy.deepcopy(value)
    return result


class Library:
    def __init__(self, root: Path | None = None) -> None:
        self.root = root or default_root()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, note_id: str) -> Path:
        return self.root / f"{note_id}.json"

    def _read(self, path: Path) -> Note | None:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return Note(
                id=str(data["id"]),
                title=str(data.get("title") or "Untitled"),
                values=_merged(data.get("values")),
                updated=float(data.get("updated", 0.0)),
                source=str(data.get("source", "")),
                source_text=str(data.get("source_text", "")),
                extras={str(k): _decode(v) for k, v in (data.get("extras") or {}).items()},
            )
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None

    def list(self) -> list[Note]:
        notes: list[Note] = []
        for path in self.root.glob("*.json"):
            note = self._read(path)
            if note is not None:
                notes.append(note)
        return sorted(notes, key=lambda n: n.updated, reverse=True)

    def get(self, note_id: str) -> Note | None:
        return self._read(self._path(note_id))

    def save(self, note: Note) -> None:
        """Атомарная запись: сначала временный файл, затем замена."""
        note.updated = time.time()
        payload = {
            "id": note.id,
            "title": note.title,
            "values": note.values,
            "updated": note.updated,
            "source": note.source,
            "extras": {k: _encode(v) for k, v in note.extras.items()},
            "source_text": note.source_text,
        }
        path = self._path(note.id)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)

    def create(
        self,
        title: str,
        values: dict[str, Any] | None = None,
        source: str = "",
        extras: dict[str, Any] | None = None,
        source_text: str = "",
    ) -> Note:
        note = Note(
            id=uuid.uuid4().hex,
            title=title.strip() or "Untitled",
            values=_merged(values),
            source=source,
            extras=copy.deepcopy(extras or {}),
            source_text=source_text,
        )
        self.save(note)
        return note

    def duplicate(self, note: Note) -> Note:
        return self.create(f"{note.title} (copy)", note.values, source="", extras=note.extras, source_text=note.source_text)

    def delete(self, note_id: str) -> None:
        self._path(note_id).unlink(missing_ok=True)
