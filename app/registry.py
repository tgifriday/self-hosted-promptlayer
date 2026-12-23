from __future__ import annotations

from typing import Any, Optional

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import PromptLabel, PromptRegistry, PromptVersion, Workspace
from app.rendering import (
    RenderError,
    detect_template_format,
    find_snippet_refs,
    render_template,
    replace_snippets,
    template_plain_text,
    to_openai_messages,
)


class RegistryError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def default_workspace(db: Session) -> Workspace:
    workspace = db.get(Workspace, 1)
    if workspace is None:
        workspace = Workspace(id=1, name="default")
        db.add(workspace)
        db.flush()
    return workspace


def get_prompt(db: Session, identifier: str, workspace_id: Optional[int] = None) -> PromptRegistry:
    workspace_id = workspace_id or default_workspace(db).id
    query = select(PromptRegistry).where(
        PromptRegistry.workspace_id == workspace_id,
        PromptRegistry.deleted.is_(False),
    )
    if identifier.isdigit():
        prompt = db.scalar(query.where(or_(PromptRegistry.id == int(identifier), PromptRegistry.prompt_name == identifier)))
    else:
        prompt = db.scalar(query.where(PromptRegistry.prompt_name == identifier))
    if prompt is None:
        raise RegistryError(f"Prompt template '{identifier}' was not found", 404)
    return prompt


def latest_version(db: Session, prompt: PromptRegistry) -> PromptVersion:
    version = db.scalar(
        select(PromptVersion)
        .where(PromptVersion.prompt_id == prompt.id, PromptVersion.archived.is_(False))
        .order_by(PromptVersion.number.desc())
    )
    if version is None:
        raise RegistryError(f"Prompt template '{prompt.prompt_name}' has no versions", 404)
    return version


def resolve_version(
    db: Session,
    prompt: PromptRegistry,
    version: Optional[int] = None,
    label: Optional[str] = None,
) -> PromptVersion:
    if version is not None and label:
        raise RegistryError("Specify either version or label, not both", 400)
    if label:
        row = db.scalar(
            select(PromptLabel).where(PromptLabel.prompt_id == prompt.id, PromptLabel.name == label)
        )
        if row is None:
            raise RegistryError(f"Release label '{label}' was not found on '{prompt.prompt_name}'", 404)
        resolved = db.get(PromptVersion, row.prompt_version_id)
        if resolved is None or resolved.archived:
            raise RegistryError(f"Release label '{label}' points to a missing or archived version", 404)
        return resolved
    if version is not None:
        resolved = db.scalar(
            select(PromptVersion).where(
                PromptVersion.prompt_id == prompt.id, PromptVersion.number == version
            )
        )
        if resolved is None:
            raise RegistryError(
                f"Version {version} was not found on '{prompt.prompt_name}'", 404
            )
        return resolved
    return latest_version(db, prompt)


def publish_prompt(
    db: Session,
    prompt_name: str,
    prompt_template: dict[str, Any],
    commit_message: Optional[str] = None,
    metadata: Optional[dict[str, Any]] = None,
    tags: Optional[list[str]] = None,
    release_labels: Optional[list[str]] = None,
    is_snippet: bool = False,
    workspace_id: Optional[int] = None,
) -> tuple[PromptRegistry, PromptVersion]:
    workspace = default_workspace(db) if workspace_id is None else db.get(Workspace, workspace_id)
    if workspace is None:
        raise RegistryError("Workspace not found", 404)
    prompt = db.scalar(
        select(PromptRegistry).where(
            PromptRegistry.workspace_id == workspace.id,
            PromptRegistry.prompt_name == prompt_name,
        )
    )
    if prompt is None:
        prompt = PromptRegistry(
            workspace_id=workspace.id,
            prompt_name=prompt_name,
            is_snippet=is_snippet,
            tags=tags or [],
        )
        db.add(prompt)
        db.flush()
    else:
        if tags is not None:
            prompt.tags = tags
        if is_snippet:
            prompt.is_snippet = True
        prompt.deleted = False

    current = db.scalar(
        select(PromptVersion)
        .where(PromptVersion.prompt_id == prompt.id)
        .order_by(PromptVersion.number.desc())
    )
    next_number = 1 if current is None else current.number + 1
    version = PromptVersion(
        prompt_id=prompt.id,
        number=next_number,
        prompt_template=prompt_template,
        metadata_json=metadata,
        model_json=(metadata or {}).get("model") if isinstance(metadata, dict) else None,
        commit_message=commit_message,
        parent_version_id=current.id if current else None,
        snippet_references_json=find_snippet_refs(prompt_template),
    )
    db.add(version)
    db.flush()
    for label_name in release_labels or []:
        assign_label(db, prompt, label_name, version.number)
    db.commit()
    db.refresh(prompt)
    db.refresh(version)
    return prompt, version


def assign_label(db: Session, prompt: PromptRegistry, name: str, version_number: int) -> PromptLabel:
    version = resolve_version(db, prompt, version=version_number)
    if version.archived:
        raise RegistryError("Cannot assign a label to an archived version", 400)
    row = db.scalar(select(PromptLabel).where(PromptLabel.prompt_id == prompt.id, PromptLabel.name == name))
    if row is None:
        row = PromptLabel(prompt_id=prompt.id, name=name, prompt_version_id=version.id)
        db.add(row)
    else:
        row.prompt_version_id = version.id
    db.flush()
    return row


def list_prompts(
    db: Session,
    name: Optional[str] = None,
    label: Optional[str] = None,
    snippets_only: Optional[bool] = None,
) -> list[PromptRegistry]:
    query = select(PromptRegistry).where(
        PromptRegistry.workspace_id == default_workspace(db).id,
        PromptRegistry.deleted.is_(False),
    )
    if name:
        query = query.where(PromptRegistry.prompt_name.ilike(f"%{name}%"))
    if snippets_only is True:
        query = query.where(PromptRegistry.is_snippet.is_(True))
    elif snippets_only is False:
        query = query.where(PromptRegistry.is_snippet.is_(False))
    prompts = list(db.scalars(query.order_by(PromptRegistry.prompt_name.asc())))
    if label:
        labeled_ids = {
            row.prompt_id
            for row in db.scalars(select(PromptLabel).where(PromptLabel.name == label))
        }
        prompts = [p for p in prompts if p.id in labeled_ids]
    return prompts


def resolve_snippets(
    db: Session,
    template: dict[str, Any],
    stack: Optional[list[str]] = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    stack = stack or []
    refs = find_snippet_refs(template)
    replacements: dict[str, str] = {}
    resolved_meta: list[dict[str, Any]] = []
    for ref in refs:
        name = ref["name"] or ""
        if name in stack:
            raise RegistryError(f"Snippet cycle detected: {' -> '.join(stack + [name])}", 400)
        snippet = db.scalar(
            select(PromptRegistry).where(
                PromptRegistry.workspace_id == default_workspace(db).id,
                PromptRegistry.prompt_name == name,
                PromptRegistry.deleted.is_(False),
            )
        )
        if snippet is None:
            raise RegistryError(f"Unresolved snippet reference @@@{name}@@@", 400)
        version_number = None
        label = None
        if ref["kind"] == "version_number":
            version_number = int(ref["value"] or "0")
        elif ref["kind"] == "label":
            label = ref["value"]
        version = resolve_version(db, snippet, version=version_number, label=label)
        nested, nested_meta = resolve_snippets(db, version.prompt_template, stack + [name])
        replacements[ref["raw"] or ""] = template_plain_text(nested)
        resolved_meta.append(
            {
                "prompt_name": snippet.prompt_name,
                "version": version.number,
                "label": label,
            }
        )
        resolved_meta.extend(nested_meta)
    return replace_snippets(template, replacements), resolved_meta


def fetch_prompt(
    db: Session,
    identifier: str,
    version: Optional[int] = None,
    label: Optional[str] = None,
    input_variables: Optional[dict[str, Any]] = None,
    resolve_snippets_flag: bool = True,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    workspace_id: Optional[int] = None,
) -> dict[str, Any]:
    prompt = get_prompt(db, identifier, workspace_id=workspace_id)
    resolved = resolve_version(db, prompt, version=version, label=label)
    template = resolved.prompt_template or {}
    snippets: list[dict[str, Any]] = []
    if resolve_snippets_flag:
        template, snippets = resolve_snippets(db, template)
    if input_variables:
        try:
            template = render_template(template, input_variables, detect_template_format(resolved.prompt_template or {}))
        except RenderError as exc:
            raise RegistryError(f"Template render error: {exc}", 400) from exc
    metadata = resolved.metadata_json or {}
    model_meta = resolved.model_json or metadata.get("model") or {}
    model_name = model or (model_meta.get("name") if isinstance(model_meta, dict) else None)
    provider_name = provider or (model_meta.get("provider") if isinstance(model_meta, dict) else None) or "openai"
    llm_kwargs = build_llm_kwargs(template, provider_name, model_name, model_meta if isinstance(model_meta, dict) else {})
    return {
        "success": True,
        "id": prompt.id,
        "prompt_name": prompt.prompt_name,
        "version": resolved.number,
        "prompt_version_id": resolved.id,
        "workspace_id": prompt.workspace_id,
        "prompt_template": template,
        "metadata": metadata or None,
        "commit_message": resolved.commit_message,
        "tags": prompt.tags or [],
        "created_at": resolved.created_at.isoformat() if resolved.created_at else None,
        "snippets": snippets,
        "llm_kwargs": llm_kwargs,
        "is_snippet": prompt.is_snippet,
    }


def build_llm_kwargs(
    template: dict[str, Any],
    provider: str,
    model_name: Optional[str],
    model_meta: dict[str, Any],
) -> dict[str, Any]:
    messages = to_openai_messages(template)
    parameters = model_meta.get("parameters") if isinstance(model_meta, dict) else {}
    kwargs: dict[str, Any] = {"model": model_name, "messages": messages}
    if isinstance(parameters, dict):
        kwargs.update(parameters)
    if provider == "anthropic":
        system_parts = [m["content"] for m in messages if m.get("role") == "system"]
        chat = [m for m in messages if m.get("role") != "system"]
        kwargs = {
            "model": model_name,
            "messages": chat,
            "max_tokens": (parameters or {}).get("max_tokens", 1024) if isinstance(parameters, dict) else 1024,
        }
        if system_parts:
            kwargs["system"] = "\n".join(system_parts)
        if isinstance(parameters, dict):
            for key in ("temperature", "top_p"):
                if key in parameters:
                    kwargs[key] = parameters[key]
    return kwargs
