from __future__ import annotations

import csv
import io
import json
import zipfile
from pathlib import Path
from typing import Any, Iterable, Optional


class ExportArchive:
    """Read a PromptLayer export from a zip or extracted folder.

    Zip members are opened in place so Windows-unsafe names such as
    ``request-logs/payloads/id:000000000101.json`` never need to be extracted.
    """

    def __init__(self, path: Path):
        self.path = Path(path)
        self._zip: Optional[zipfile.ZipFile] = None
        if self.path.is_dir():
            names = [p.relative_to(self.path).as_posix() for p in self.path.rglob("*") if p.is_file()]
        elif zipfile.is_zipfile(self.path):
            self._zip = zipfile.ZipFile(self.path)
            names = [n for n in self._zip.namelist() if not n.endswith("/")]
        else:
            raise FileNotFoundError(f"{path} is neither a folder nor a zip archive")
        self.names = names

    def close(self) -> None:
        if self._zip is not None:
            self._zip.close()

    def read_bytes(self, name: str) -> bytes:
        if self._zip is not None:
            with self._zip.open(name) as handle:
                return handle.read()
        return (self.path / name).read_bytes()

    def read_text(self, name: str) -> str:
        return self.read_bytes(name).decode("utf-8-sig")

    def find(self, suffix: str) -> list[str]:
        suffix = suffix.lstrip("/")
        return [name for name in self.names if name.endswith(suffix) or name == suffix]

    def first(self, *suffixes: str) -> Optional[str]:
        for suffix in suffixes:
            matches = self.find(suffix)
            if matches:
                matches.sort(key=len)
                return matches[0]
        return None

    def json(self, name: str) -> Any:
        return json.loads(self.read_text(name))

    def table(self, *suffixes: str) -> list[dict[str, Any]]:
        name = self.first(*suffixes)
        if not name:
            return []
        if name.endswith(".csv"):
            return read_csv(self.read_text(name))
        data = self.json(name)
        if isinstance(data, list):
            return [row for row in data if isinstance(row, dict)]
        if isinstance(data, dict):
            for key in ("items", "rows", "data", "prompts", "versions"):
                if isinstance(data.get(key), list):
                    return [row for row in data[key] if isinstance(row, dict)]
        return []

    def csv_tables(self) -> dict[str, list[dict[str, Any]]]:
        tables: dict[str, list[dict[str, Any]]] = {}
        for name in self.names:
            if name.lower().endswith(".csv"):
                tables[name] = read_csv(self.read_text(name))
        return tables


def read_csv(text: str) -> list[dict[str, Any]]:
    handle = io.StringIO(text)
    reader = csv.DictReader(handle)
    rows = []
    for raw in reader:
        row = {}
        for key, value in (raw or {}).items():
            if key is None:
                continue
            row[key.strip()] = value
        rows.append(row)
    return rows


def parse_jsonish(value: Any) -> Any:
    if value is None or value == "":
        return None
    if isinstance(value, (dict, list, int, float, bool)):
        return value
    text = str(value).strip()
    if not text:
        return None
    if text[0] in "{[":
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return value
    return value


def as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    return str(value).strip().lower() in {"1", "true", "t", "yes", "y"}


def as_list(value: Any) -> list[Any]:
    parsed = parse_jsonish(value)
    if parsed is None:
        return []
    if isinstance(parsed, list):
        return parsed
    if isinstance(parsed, dict):
        if "labels" in parsed and isinstance(parsed["labels"], list):
            return parsed["labels"]
        return [parsed]
    text = str(parsed).strip()
    if not text:
        return []
    return [part.strip() for part in text.split(",") if part.strip()]


def label_names(value: Any) -> list[str]:
    names: list[str] = []
    for item in as_list(value):
        if isinstance(item, dict):
            name = item.get("name") or item.get("release_label") or item.get("label")
            if name:
                names.append(str(name))
        elif item:
            names.append(str(item))
    return names


def colon_payload_id(name: str) -> Optional[int]:
    # Matches request-logs/payloads/id:000000000101.json and similar colon names.
    base = name.rsplit("/", 1)[-1]
    if ":" not in base or not base.endswith(".json"):
        return None
    digits = "".join(ch for ch in base.split(":", 1)[-1] if ch.isdigit())
    return int(digits) if digits else None
