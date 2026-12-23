from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import require_api_key
from app.db import get_db
from app.models import PromptLabel, PromptVersion
from app.registry import (
    RegistryError,
    assign_label,
    fetch_prompt,
    get_prompt,
    latest_version,
    list_prompts,
    publish_prompt,
    resolve_version,
)
from sqlalchemy import select

router = APIRouter()


class GetPromptBody(BaseModel):
    version: Optional[int] = Field(default=None, gt=0)
    workspace_id: Optional[int] = None
    label: Optional[str] = None
    provider: Optional[str] = None
    input_variables: Optional[dict[str, Any]] = None
    metadata_filters: Optional[dict[str, str]] = None
    model: Optional[str] = None
    model_parameter_overrides: Optional[dict[str, Any]] = None


class PublishBody(BaseModel):
    prompt_template: dict[str, Any]
    prompt_version: dict[str, Any]
    release_labels: Optional[list[str]] = None
    external_ids: Optional[list[dict[str, Any]]] = None


class LabelBody(BaseModel):
    prompt_version_number: int
    name: str


class MoveLabelBody(BaseModel):
    prompt_version_number: int


def _http(exc: RegistryError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.message)


@router.post("/prompt-templates/{identifier}")
def get_prompt_template(
    identifier: str,
    body: Optional[GetPromptBody] = None,
    db: Session = Depends(get_db),
    _: str = Depends(require_api_key),
) -> dict[str, Any]:
    payload = body or GetPromptBody()
    try:
        result = fetch_prompt(
            db,
            identifier,
            version=payload.version,
            label=payload.label,
            input_variables=payload.input_variables,
            provider=payload.provider,
            model=payload.model,
            workspace_id=payload.workspace_id,
        )
    except RegistryError as exc:
        raise _http(exc) from exc
    if payload.model_parameter_overrides and isinstance(result.get("llm_kwargs"), dict):
        result["llm_kwargs"].update(payload.model_parameter_overrides)
    return result


@router.get("/prompt-templates/{identifier}")
def get_prompt_template_raw(
    identifier: str,
    version: Optional[int] = Query(default=None, gt=0),
    label: Optional[str] = None,
    resolve_snippets: bool = True,
    include_llm_kwargs: bool = False,
    db: Session = Depends(get_db),
    _: str = Depends(require_api_key),
) -> dict[str, Any]:
    try:
        result = fetch_prompt(
            db,
            identifier,
            version=version,
            label=label,
            resolve_snippets_flag=resolve_snippets,
        )
    except RegistryError as exc:
        raise _http(exc) from exc
    if not include_llm_kwargs:
        result["llm_kwargs"] = None
    return result


@router.get("/prompt-templates")
def list_prompt_templates(
    page: int = 1,
    per_page: int = 50,
    label: Optional[str] = None,
    name: Optional[str] = None,
    db: Session = Depends(get_db),
    _: str = Depends(require_api_key),
) -> dict[str, Any]:
    prompts = list_prompts(db, name=name, label=label)
    total = len(prompts)
    page = max(page, 1)
    per_page = min(max(per_page, 1), 200)
    start = (page - 1) * per_page
    items = []
    for prompt in prompts[start : start + per_page]:
        version = latest_version(db, prompt)
        items.append(
            {
                "id": prompt.id,
                "prompt_name": prompt.prompt_name,
                "prompt_template": version.prompt_template,
                "metadata": version.metadata_json,
                "commit_message": version.commit_message,
                "version": version.number,
                "tags": prompt.tags or [],
                "is_snippet": prompt.is_snippet,
                "external_ids": [],
            }
        )
    pages = max((total + per_page - 1) // per_page, 1)
    return {
        "items": items,
        "page": page,
        "pages": pages,
        "per_page": per_page,
        "total": total,
        "has_next": page < pages,
        "has_prev": page > 1,
        "next_num": page + 1 if page < pages else page,
        "prev_num": page - 1 if page > 1 else 1,
    }


@router.post("/rest/prompt-templates")
def publish_template(
    body: PublishBody,
    db: Session = Depends(get_db),
    _: str = Depends(require_api_key),
) -> dict[str, Any]:
    meta = body.prompt_template or {}
    version_payload = body.prompt_version or {}
    prompt_name = meta.get("prompt_name")
    template = version_payload.get("prompt_template")
    if not prompt_name or not isinstance(template, dict):
        raise HTTPException(status_code=422, detail="prompt_name and prompt_version.prompt_template are required")
    try:
        prompt, version = publish_prompt(
            db,
            prompt_name=prompt_name,
            prompt_template=template,
            commit_message=version_payload.get("commit_message"),
            metadata=version_payload.get("metadata"),
            tags=meta.get("tags") or [],
            release_labels=body.release_labels,
            is_snippet=bool(meta.get("is_snippet") or version_payload.get("is_snippet")),
            workspace_id=meta.get("workspace_id"),
        )
    except RegistryError as exc:
        raise _http(exc) from exc
    labels = [row.name for row in db.scalars(select(PromptLabel).where(PromptLabel.prompt_id == prompt.id))]
    return {
        "id": prompt.id,
        "prompt_name": prompt.prompt_name,
        "prompt_version_id": version.id,
        "version_number": version.number,
        "tags": prompt.tags or [],
        "prompt_template": version.prompt_template,
        "external_ids": body.external_ids or [],
        "release_labels": labels,
        "metadata": version.metadata_json,
        "commit_message": version.commit_message,
    }


@router.get("/prompt-templates/{identifier}/labels")
def get_labels(
    identifier: str,
    db: Session = Depends(get_db),
    _: str = Depends(require_api_key),
) -> dict[str, Any]:
    try:
        prompt = get_prompt(db, identifier)
    except RegistryError as exc:
        raise _http(exc) from exc
    rows = list(db.scalars(select(PromptLabel).where(PromptLabel.prompt_id == prompt.id)))
    release_labels = []
    for row in rows:
        version = db.get(PromptVersion, row.prompt_version_id)
        release_labels.append(
            {
                "prompt_version_id": row.prompt_version_id,
                "prompt_version_number": version.number if version else None,
                "release_label": row.name,
                "release_label_id": row.id,
            }
        )
    return {"release_labels": release_labels}


@router.post("/prompts/{prompt_id}/label")
def create_label(
    prompt_id: int,
    body: LabelBody,
    db: Session = Depends(get_db),
    _: str = Depends(require_api_key),
) -> dict[str, Any]:
    try:
        prompt = get_prompt(db, str(prompt_id))
        row = assign_label(db, prompt, body.name, body.prompt_version_number)
        db.commit()
        db.refresh(row)
    except RegistryError as exc:
        raise _http(exc) from exc
    return {
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "id": row.id,
        "name": row.name,
        "prompt_id": row.prompt_id,
        "prompt_version_id": row.prompt_version_id,
    }


@router.patch("/prompt-labels/{prompt_label_id}")
def move_label(
    prompt_label_id: int,
    body: MoveLabelBody,
    db: Session = Depends(get_db),
    _: str = Depends(require_api_key),
) -> dict[str, Any]:
    row = db.get(PromptLabel, prompt_label_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Label not found")
    prompt = get_prompt(db, str(row.prompt_id))
    try:
        version = resolve_version(db, prompt, version=body.prompt_version_number)
        row.prompt_version_id = version.id
        db.commit()
        db.refresh(row)
    except RegistryError as exc:
        raise _http(exc) from exc
    return {
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "id": row.id,
        "name": row.name,
        "prompt_id": row.prompt_id,
        "prompt_version_id": row.prompt_version_id,
    }
