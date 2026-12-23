from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import SessionLocal, init_db
from app.models import (
    Dataset,
    DatasetRow,
    PromptLabel,
    PromptRegistry,
    PromptVersion,
    RequestLog,
    Workspace,
)
from app.rendering import find_snippet_refs
from app.timeutil import parse_timestamp
from importer.reader import (
    ExportArchive,
    as_bool,
    colon_payload_id,
    label_names,
    parse_jsonish,
)


SECTIONS = ("prompts", "datasets", "logs")
SECTION_ALIASES = {
    "prompt": "prompts",
    "prompts": "prompts",
    "dataset": "datasets",
    "datasets": "datasets",
    "log": "logs",
    "logs": "logs",
    "requests": "logs",
    "request-logs": "logs",
    "request_logs": "logs",
}


@dataclass
class ImportReport:
    dry_run: bool
    counts: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    warnings: list[str] = field(default_factory=list)
    unresolved_snippets: list[str] = field(default_factory=list)
    media_urls: list[str] = field(default_factory=list)
    malformed: list[str] = field(default_factory=list)

    def warn(self, message: str) -> None:
        if message not in self.warnings:
            self.warnings.append(message)

    def bump(self, key: str, amount: int = 1) -> None:
        self.counts[key] += amount

    def render(self) -> str:
        lines = [
            "Dry run — nothing was written." if self.dry_run else "Import complete.",
            "",
            "Summary",
        ]
        if not self.counts:
            lines.append("  nothing imported")
        for key in sorted(self.counts):
            lines.append(f"  {self.counts[key]:>8}  {key}")
        if self.unresolved_snippets:
            lines.append("")
            lines.append("Unresolved snippet references")
            for item in self.unresolved_snippets:
                lines.append(f"  - {item}")
        if self.media_urls:
            lines.append("")
            lines.append("Unbundled external media URLs")
            for url in self.media_urls:
                lines.append(f"  - {url}")
        if self.malformed:
            lines.append("")
            lines.append("Malformed rows")
            for item in self.malformed:
                lines.append(f"  - {item}")
        if self.warnings:
            lines.append("")
            lines.append("Warnings")
            for item in self.warnings:
                lines.append(f"  - {item}")
        return "\n".join(lines)


def normalize_sections(only: Optional[str]) -> list[str]:
    if not only:
        return list(SECTIONS)
    sections = []
    for part in only.split(","):
        key = SECTION_ALIASES.get(part.strip().lower())
        if not key:
            raise ValueError(f"unknown --only section: {part}")
        if key not in sections:
            sections.append(key)
    return sections


def run_import(
    export_path: Path,
    dry_run: bool = False,
    only: Optional[str] = None,
    since: Optional[datetime] = None,
    workspace: Optional[str] = None,
    limit: Optional[int] = None,
) -> ImportReport:
    sections = normalize_sections(only)
    archive = ExportArchive(export_path)
    report = ImportReport(dry_run=dry_run)
    try:
        bundle = load_bundle(archive, report)
        if workspace:
            bundle = filter_workspace(bundle, str(workspace), report)
        if dry_run:
            preview(bundle, report, sections, since, limit)
            return report
        init_db()
        db = SessionLocal()
        try:
            if "prompts" in sections:
                import_prompts(db, bundle, report)
            if "datasets" in sections:
                import_datasets(db, bundle, report)
            if "logs" in sections:
                import_logs(db, bundle, report, since=since, limit=limit)
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
        return report
    finally:
        archive.close()


def load_bundle(archive: ExportArchive, report: ImportReport) -> dict[str, Any]:
    csv_tables = archive.csv_tables()
    registry = archive.table("prompts/prompt_registry.json", "prompt_registry.json", "prompt_registry.csv")
    versions = archive.table("prompts/prompt_versions.json", "prompt_versions.json", "prompt_versions.csv")
    labels = archive.table("prompts/prompt_labels.json", "prompt_labels.json", "prompt_labels.csv")
    datasets = archive.table("datasets/datasets.json", "datasets.json", "datasets.csv")
    dataset_groups = archive.table("datasets/dataset_groups.json", "dataset_groups.json")
    dataset_rows = archive.table("datasets/dataset_rows.json", "dataset_rows.json", "dataset_rows.csv")
    logs = archive.table(
        "request-logs/request_logs_v2.json",
        "request_logs_v2.json",
        "request_logs.csv",
        "request_logs_v2.csv",
    )
    snippets = archive.table("snippets/snippets.json", "snippets.json")
    media = archive.table("request-logs/media_refs.json", "media_refs.json")
    workspaces = archive.table("identity/workspaces.json", "workspaces.json")

    # CSV exports may ship one combined prompt file with the guide's column names.
    if not versions:
        for name, rows in csv_tables.items():
            headers = set(rows[0].keys()) if rows else set()
            if {"prompt_template_json", "version_id"} <= headers or {"prompt_id", "prompt_template_json"} <= headers:
                versions = rows
                report.warn(f"using prompt versions from {name}")
            elif {"prompt_name", "prompt_id"} <= headers and not registry:
                registry = rows
            elif {"request_start_time"} <= headers or {"id", "engine"} <= headers:
                if not logs:
                    logs = rows
            elif {"variables"} <= headers or {"dataset_id"} <= headers:
                if not dataset_rows:
                    dataset_rows = rows

    payloads = {}
    for name in archive.names:
        payload_id = colon_payload_id(name)
        if payload_id is not None:
            payloads[payload_id] = archive.json(name)

    for item in media:
        url = item.get("url") or item.get("media_url") or item.get("href")
        if url:
            report.media_urls.append(str(url))

    return {
        "registry": registry,
        "versions": versions,
        "labels": labels,
        "datasets": datasets,
        "dataset_groups": dataset_groups,
        "dataset_rows": dataset_rows,
        "logs": logs,
        "snippets": snippets,
        "payloads": payloads,
        "workspaces": workspaces,
        "media": media,
    }


def filter_workspace(bundle: dict[str, Any], workspace: str, report: ImportReport) -> dict[str, Any]:
    def keep(row: dict[str, Any]) -> bool:
        value = row.get("workspace_id")
        return value is None or str(value) == workspace

    filtered = dict(bundle)
    for key in ("registry", "versions", "labels", "datasets", "dataset_groups", "dataset_rows", "logs"):
        filtered[key] = [row for row in bundle.get(key) or [] if keep(row)]
    report.warn(f"filtered export to workspace {workspace}")
    return filtered


def preview(
    bundle: dict[str, Any],
    report: ImportReport,
    sections: list[str],
    since: Optional[datetime],
    limit: Optional[int],
) -> None:
    if "prompts" in sections:
        prompt_ids = {str(row.get("id") or row.get("prompt_id")) for row in bundle["registry"]}
        if not prompt_ids:
            prompt_ids = {str(row.get("prompt_id")) for row in bundle["versions"] if row.get("prompt_id") is not None}
        report.bump("prompts", len(prompt_ids))
        report.bump("prompt versions", len(bundle["versions"]))
        labels = 0
        for row in bundle["versions"]:
            labels += len(label_names(row.get("release_labels_json") or row.get("release_labels")))
        labels += len(bundle["labels"])
        report.bump("release labels", labels)
        _collect_unresolved_preview(bundle, report)
    if "datasets" in sections:
        groups = bundle["dataset_groups"] or bundle["datasets"]
        report.bump("datasets", len(groups) or len({row.get("dataset_id") for row in bundle["dataset_rows"]}))
        report.bump("dataset rows", len(bundle["dataset_rows"]))
    if "logs" in sections:
        selected = _select_logs(bundle["logs"], since, limit)
        report.bump("request logs", len(selected))
        report.bump("request log payloads", len(bundle["payloads"]))


def import_prompts(db: Session, bundle: dict[str, Any], report: ImportReport) -> None:
    workspace = _workspace(db, bundle)
    registry_by_source = {str(row.get("id") or row.get("prompt_id")): row for row in bundle["registry"]}
    versions = list(bundle["versions"])
    if not versions and bundle["registry"]:
        report.malformed.append("prompt registry was present but no prompt versions were found")

    # Pass 1: create every prompt and version before labels or snippets are wired.
    prompt_map: dict[str, PromptRegistry] = {}
    version_map: dict[str, PromptVersion] = {}
    snippet_names = {
        str(item.get("prompt_name") or item.get("name"))
        for item in bundle.get("snippets") or []
        if item.get("prompt_name") or item.get("name")
    }

    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in versions:
        prompt_id = str(row.get("prompt_id") or row.get("id") or "")
        if not prompt_id:
            report.malformed.append("prompt version row missing prompt_id")
            continue
        grouped[prompt_id].append(row)

    for source_prompt_id, rows in grouped.items():
        meta = registry_by_source.get(source_prompt_id) or rows[0]
        name = meta.get("prompt_name") or meta.get("name") or f"prompt-{source_prompt_id}"
        is_snippet = as_bool(meta.get("is_snippet")) or name in snippet_names
        prompt = db.scalar(
            select(PromptRegistry).where(
                PromptRegistry.workspace_id == workspace.id,
                PromptRegistry.source_prompt_id == source_prompt_id,
            )
        )
        if prompt is None:
            prompt = db.scalar(
                select(PromptRegistry).where(
                    PromptRegistry.workspace_id == workspace.id,
                    PromptRegistry.prompt_name == name,
                )
            )
        if prompt is None:
            prompt = PromptRegistry(
                workspace_id=workspace.id,
                prompt_name=name,
                is_snippet=is_snippet,
                tags=parse_jsonish(meta.get("tags")) or [],
                source_prompt_id=source_prompt_id,
            )
            db.add(prompt)
            db.flush()
            report.bump("prompts")
        else:
            prompt.is_snippet = prompt.is_snippet or is_snippet
            prompt.source_prompt_id = prompt.source_prompt_id or source_prompt_id
            report.bump("prompts already present")
        prompt_map[source_prompt_id] = prompt

        for row in sorted(rows, key=lambda item: int(item.get("version") or item.get("number") or 0)):
            source_version_id = str(row.get("version_id") or row.get("id") or "")
            number = int(row.get("version") or row.get("number") or 0)
            if not source_version_id or not number:
                report.malformed.append(f"prompt {name} has a version row without version_id/number")
                continue
            existing = db.scalar(select(PromptVersion).where(PromptVersion.source_version_id == source_version_id))
            if existing is None:
                existing = db.scalar(
                    select(PromptVersion).where(
                        PromptVersion.prompt_id == prompt.id, PromptVersion.number == number
                    )
                )
            template = parse_jsonish(row.get("prompt_template_json") or row.get("prompt_template")) or {}
            if not isinstance(template, dict):
                report.malformed.append(f"version {source_version_id} prompt_template_json is not an object")
                template = {"type": "completion", "content": [{"type": "text", "text": str(template)}]}
            metadata = parse_jsonish(row.get("metadata_json") or row.get("metadata")) or {}
            model = parse_jsonish(row.get("model_json") or row.get("model"))
            if existing is None:
                existing = PromptVersion(
                    prompt_id=prompt.id,
                    number=number,
                    prompt_template=template,
                    model_json=model if isinstance(model, dict) else None,
                    metadata_json=metadata if isinstance(metadata, dict) else {"value": metadata},
                    commit_message=row.get("commit_message"),
                    archived=as_bool(row.get("archived")),
                    source_version_id=source_version_id,
                    snippet_references_json=parse_jsonish(row.get("snippet_references_json"))
                    or find_snippet_refs(template),
                )
                db.add(existing)
                db.flush()
                report.bump("prompt versions")
            else:
                report.bump("prompt versions skipped (already imported)")
            version_map[source_version_id] = existing

    db.flush()

    # Pass 2: restore labels onto the exact version_id row. Never infer from is_latest_active.
    for row in versions:
        source_version_id = str(row.get("version_id") or row.get("id") or "")
        version = version_map.get(source_version_id)
        if version is None:
            continue
        names = label_names(row.get("release_labels_json") or row.get("release_labels"))
        for label in bundle["labels"]:
            label_version = str(label.get("prompt_version_id") or label.get("version_id") or "")
            if label_version == source_version_id:
                name = label.get("name") or label.get("release_label")
                if name:
                    names.append(str(name))
        for name in dict.fromkeys(names):
            current = db.scalar(
                select(PromptLabel).where(PromptLabel.prompt_id == version.prompt_id, PromptLabel.name == name)
            )
            if current is None:
                db.add(PromptLabel(prompt_id=version.prompt_id, name=name, prompt_version_id=version.id))
                report.bump("release labels")
            elif current.prompt_version_id != version.id:
                # Later rows may move a label; keep the mapping from this version_id only if
                # this row is the one that listed the label.
                current.prompt_version_id = version.id
                report.bump("release labels updated")
            else:
                report.bump("release labels skipped (already imported)")

    # Resolve snippet references after every version exists.
    known_names = {
        prompt.prompt_name
        for prompt in db.scalars(select(PromptRegistry).where(PromptRegistry.workspace_id == workspace.id))
    }
    for version in version_map.values():
        refs = version.snippet_references_json or find_snippet_refs(version.prompt_template or {})
        for ref in refs if isinstance(refs, list) else []:
            name = ref.get("name") if isinstance(ref, dict) else None
            if not name:
                raw = ref.get("raw") if isinstance(ref, dict) else str(ref)
                name = str(raw).strip("@")
            if name and name not in known_names:
                item = f"{version.source_version_id}: @@@{name}@@@"
                if item not in report.unresolved_snippets:
                    report.unresolved_snippets.append(item)
        # Also scan template text in case snippet_references_json was empty.
        for ref in find_snippet_refs(version.prompt_template or {}):
            if ref["name"] not in known_names:
                item = f"{version.source_version_id}: {ref['raw']}"
                if item not in report.unresolved_snippets:
                    report.unresolved_snippets.append(item)


def import_datasets(db: Session, bundle: dict[str, Any], report: ImportReport) -> None:
    workspace = _workspace(db, bundle)
    groups = {str(row.get("id")): row for row in bundle.get("dataset_groups") or []}
    datasets = bundle.get("datasets") or []
    rows_by_dataset: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in bundle.get("dataset_rows") or []:
        rows_by_dataset[str(row.get("dataset_id"))].append(row)

    if not datasets and rows_by_dataset:
        datasets = [{"id": dataset_id, "name": f"dataset-{dataset_id}"} for dataset_id in rows_by_dataset]

    for item in datasets:
        source_id = str(item.get("id") or item.get("dataset_id") or "")
        if not source_id:
            continue
        group = groups.get(str(item.get("dataset_group_id") or ""), {})
        name = item.get("name") or group.get("name") or f"dataset-{source_id}"
        dataset = db.scalar(select(Dataset).where(Dataset.source_dataset_id == source_id))
        if dataset is None:
            dataset = Dataset(
                workspace_id=workspace.id,
                name=name,
                source_dataset_id=source_id,
                source_group_id=str(item.get("dataset_group_id") or "") or None,
                version_number=item.get("version_number"),
            )
            db.add(dataset)
            db.flush()
            report.bump("datasets")
        else:
            report.bump("datasets skipped (already imported)")
        for index, row in enumerate(rows_by_dataset.get(source_id, [])):
            source_row_id = str(row.get("id") or index)
            existing = db.scalar(
                select(DatasetRow).where(
                    DatasetRow.dataset_id == dataset.id, DatasetRow.source_row_id == source_row_id
                )
            )
            if existing is not None:
                report.bump("dataset rows skipped (already imported)")
                continue
            variables = parse_jsonish(row.get("variables") or row.get("variables_json")) or {}
            if not isinstance(variables, dict):
                variables = {"value": variables}
            db.add(
                DatasetRow(
                    dataset_id=dataset.id,
                    row_index=int(row.get("row_index") or index),
                    variables=variables,
                    source_row_id=source_row_id,
                )
            )
            report.bump("dataset rows")


def import_logs(
    db: Session,
    bundle: dict[str, Any],
    report: ImportReport,
    since: Optional[datetime],
    limit: Optional[int],
) -> None:
    workspace = _workspace(db, bundle)
    prompt_by_source = {
        prompt.source_prompt_id: prompt
        for prompt in db.scalars(select(PromptRegistry).where(PromptRegistry.workspace_id == workspace.id))
        if prompt.source_prompt_id
    }
    selected = _select_logs(bundle.get("logs") or [], since, limit)
    for row in selected:
        source_id = str(row.get("id") or row.get("request_id") or "")
        if not source_id:
            report.malformed.append("request log missing id")
            continue
        existing = db.scalar(select(RequestLog).where(RequestLog.source_request_id == source_id))
        if existing is not None:
            report.bump("request logs skipped (already imported)")
            continue
        payload = {}
        try:
            payload = bundle["payloads"].get(int(source_id)) or {}
        except ValueError:
            payload = {}
        merged = {**row, **payload}
        start = parse_timestamp(merged.get("request_start_time") or merged.get("created_at"))
        end = parse_timestamp(merged.get("request_end_time")) or start
        prompt = prompt_by_source.get(str(merged.get("prompt_id") or ""))
        db.add(
            RequestLog(
                workspace_id=workspace.id,
                prompt_id=prompt.id if prompt else None,
                prompt_name=(prompt.prompt_name if prompt else merged.get("prompt_name")),
                prompt_version_number=_maybe_int(merged.get("prompt_version_number")),
                span_id=merged.get("span_id"),
                trace_id=merged.get("trace_id"),
                request_start_time=start,
                request_end_time=end,
                engine=merged.get("engine") or merged.get("model"),
                provider=merged.get("provider_type") or merged.get("provider"),
                status=merged.get("status") or "SUCCESS",
                error_type=merged.get("error_type"),
                error_message=merged.get("error_message"),
                input_tokens=_maybe_int(merged.get("input_tokens")),
                output_tokens=_maybe_int(merged.get("output_tokens")),
                price=_maybe_float(merged.get("price") or merged.get("cost")),
                score=_maybe_float(merged.get("score")),
                function_name=merged.get("function_name"),
                input_payload=parse_jsonish(merged.get("function_kwargs") or merged.get("input") or merged.get("prompt_preview")),
                output_payload=parse_jsonish(merged.get("request_response") or merged.get("output") or merged.get("request_response_preview")),
                tags=parse_jsonish(merged.get("tags")) or [],
                metadata_json=parse_jsonish(merged.get("metadata") or merged.get("metadata_json")),
                prompt_input_variables=parse_jsonish(
                    merged.get("prompt_input_variables") or merged.get("prompt_input_variables_preview")
                ),
                source_request_id=source_id,
            )
        )
        report.bump("request logs")
        if payload == {} and bundle["payloads"]:
            report.bump("request logs without payload file")


def _workspace(db: Session, bundle: dict[str, Any]) -> Workspace:
    source_ids = {
        str(row.get("workspace_id"))
        for key in ("registry", "versions", "logs", "datasets")
        for row in bundle.get(key) or []
        if row.get("workspace_id") is not None
    }
    workspace = db.get(Workspace, 1)
    if workspace is None:
        workspace = Workspace(id=1, name="default")
        db.add(workspace)
        db.flush()
    if len(source_ids) == 1:
        source = next(iter(source_ids))
        workspace.source_workspace_id = workspace.source_workspace_id or source
        names = {str(row.get("id")): row.get("name") for row in bundle.get("workspaces") or []}
        if names.get(source):
            workspace.name = names[source]
    return workspace


def _select_logs(rows: list[dict[str, Any]], since: Optional[datetime], limit: Optional[int]) -> list[dict[str, Any]]:
    selected = []
    for row in rows:
        start = parse_timestamp(row.get("request_start_time") or row.get("created_at"))
        if since and start and start < since:
            continue
        selected.append(row)
        if limit is not None and len(selected) >= limit:
            break
    return selected


def _collect_unresolved_preview(bundle: dict[str, Any], report: ImportReport) -> None:
    names = {
        str(row.get("prompt_name") or row.get("name"))
        for row in (bundle.get("registry") or []) + (bundle.get("versions") or [])
        if row.get("prompt_name") or row.get("name")
    }
    for row in bundle.get("versions") or []:
        template = parse_jsonish(row.get("prompt_template_json") or row.get("prompt_template")) or {}
        if not isinstance(template, dict):
            continue
        for ref in find_snippet_refs(template):
            if ref["name"] not in names:
                item = f"{row.get('version_id') or row.get('id')}: {ref['raw']}"
                if item not in report.unresolved_snippets:
                    report.unresolved_snippets.append(item)


def _maybe_int(value: Any) -> Optional[int]:
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _maybe_float(value: Any) -> Optional[float]:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
