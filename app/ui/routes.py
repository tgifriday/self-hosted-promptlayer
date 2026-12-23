from __future__ import annotations

import csv
import difflib
import io
import json
from typing import Any, Optional

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import SESSION_COOKIE, api_key_valid, issue_session_token, request_authenticated
from app.config import get_settings
from app.db import get_db
from app.models import Dataset, DatasetRow, EvalRun, PromptLabel, PromptVersion, RequestLog
from app.providers import ProviderError, available_providers, run_chat
from app.registry import (
    RegistryError,
    assign_label,
    default_workspace,
    fetch_prompt,
    get_prompt,
    latest_version,
    list_prompts,
    publish_prompt,
    resolve_version,
)
from app.rendering import detect_template_format, extract_variables, template_plain_text, to_openai_messages

router = APIRouter()
templates = Jinja2Templates(directory="app/ui/templates")
def _pretty(value: Any) -> str:
    if value is None:
        return "—"
    return json.dumps(value, indent=2, default=str, ensure_ascii=False)


templates.env.filters["pretty"] = _pretty


def _guard(request: Request) -> Optional[RedirectResponse]:
    if request_authenticated(request):
        return None
    return RedirectResponse(url=f"/login?next={request.url.path}", status_code=303)


def _ctx(request: Request, **extra: Any) -> dict[str, Any]:
    settings = get_settings()
    data = {
        "request": request,
        "mode_b": settings.mode_b_enabled,
        "providers": available_providers(),
        "workspace_name": "default",
    }
    data.update(extra)
    return data


@router.get("/login", response_class=HTMLResponse)
def login_form(request: Request, next: str = "/") -> HTMLResponse:
    return templates.TemplateResponse("login.html", _ctx(request, next=next, error=None))


@router.post("/login")
def login(request: Request, api_key: str = Form(...), next: str = Form("/")):
    if not api_key_valid(api_key):
        return templates.TemplateResponse(
            "login.html", _ctx(request, next=next, error="Invalid API key"), status_code=401
        )
    response = RedirectResponse(url=next or "/", status_code=303)
    response.set_cookie(SESSION_COOKIE, issue_session_token(), httponly=True, samesite="lax")
    return response


@router.post("/logout")
def logout() -> RedirectResponse:
    response = RedirectResponse(url="/login", status_code=303)
    response.delete_cookie(SESSION_COOKIE)
    return response


@router.get("/", response_class=HTMLResponse)
def home(request: Request, q: Optional[str] = None, kind: Optional[str] = None, db: Session = Depends(get_db)):
    redirect = _guard(request)
    if redirect:
        return redirect
    snippets_only = True if kind == "snippets" else False if kind == "prompts" else None
    prompts = list_prompts(db, name=q, snippets_only=snippets_only)
    rows = []
    for prompt in prompts:
        version = latest_version(db, prompt)
        labels = list(db.scalars(select(PromptLabel).where(PromptLabel.prompt_id == prompt.id)))
        rows.append(
            {
                "id": prompt.id,
                "name": prompt.prompt_name,
                "is_snippet": prompt.is_snippet,
                "latest": version.number,
                "labels": [label.name for label in labels],
                "tags": prompt.tags or [],
            }
        )
    return templates.TemplateResponse(
        "registry.html",
        _ctx(request, prompts=rows, q=q or "", kind=kind or "all", empty=len(rows) == 0 and not q),
    )


@router.get("/prompts/new", response_class=HTMLResponse)
def new_prompt_form(request: Request):
    redirect = _guard(request)
    if redirect:
        return redirect
    return templates.TemplateResponse("editor.html", _ctx(request, prompt=None, error=None))


@router.post("/prompts/new")
def new_prompt(
    request: Request,
    prompt_name: str = Form(...),
    template_type: str = Form("chat"),
    template_format: str = Form("f-string"),
    body: str = Form(...),
    commit_message: str = Form(""),
    is_snippet: Optional[str] = Form(None),
    db: Session = Depends(get_db),
):
    redirect = _guard(request)
    if redirect:
        return redirect
    template = _build_template(template_type, template_format, body)
    prompt, _version = publish_prompt(
        db,
        prompt_name=prompt_name.strip(),
        prompt_template=template,
        commit_message=commit_message or None,
        is_snippet=bool(is_snippet),
    )
    return RedirectResponse(url=f"/prompts/{prompt.id}", status_code=303)


@router.get("/prompts/{prompt_id}", response_class=HTMLResponse)
def prompt_detail(
    prompt_id: int,
    request: Request,
    version: Optional[int] = None,
    compare: Optional[int] = None,
    db: Session = Depends(get_db),
):
    redirect = _guard(request)
    if redirect:
        return redirect
    try:
        prompt = get_prompt(db, str(prompt_id))
    except RegistryError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    versions = list(
        db.scalars(
            select(PromptVersion)
            .where(PromptVersion.prompt_id == prompt.id)
            .order_by(PromptVersion.number.desc())
        )
    )
    selected = resolve_version(db, prompt, version=version) if version else latest_version(db, prompt)
    labels = list(db.scalars(select(PromptLabel).where(PromptLabel.prompt_id == prompt.id)))
    label_map = {}
    for label in labels:
        target = db.get(PromptVersion, label.prompt_version_id)
        label_map[label.name] = target.number if target else None
    diff = None
    if compare:
        other = resolve_version(db, prompt, version=compare)
        diff = _diff_text(template_plain_text(other.prompt_template), template_plain_text(selected.prompt_template))
    preview = None
    preview_plain = None
    preview_error = None
    try:
        fetched = fetch_prompt(db, prompt.prompt_name, version=selected.number)
        preview = fetched["prompt_template"]
        preview_plain = template_plain_text(preview)
    except RegistryError as exc:
        preview_error = exc.message
    return templates.TemplateResponse(
        "prompt_detail.html",
        _ctx(
            request,
            prompt=prompt,
            versions=versions,
            selected=selected,
            labels=labels,
            label_map=label_map,
            variables=extract_variables(selected.prompt_template or {}),
            template_format=detect_template_format(selected.prompt_template or {}),
            plain=template_plain_text(selected.prompt_template or {}),
            preview=preview,
            preview_plain=preview_plain,
            preview_error=preview_error,
            compare=compare,
            diff=diff,
        ),
    )


@router.post("/prompts/{prompt_id}/versions")
def save_version(
    prompt_id: int,
    request: Request,
    template_type: str = Form("chat"),
    template_format: str = Form("f-string"),
    body: str = Form(...),
    commit_message: str = Form(""),
    db: Session = Depends(get_db),
):
    redirect = _guard(request)
    if redirect:
        return redirect
    prompt = get_prompt(db, str(prompt_id))
    template = _build_template(template_type, template_format, body)
    publish_prompt(
        db,
        prompt_name=prompt.prompt_name,
        prompt_template=template,
        commit_message=commit_message or None,
        is_snippet=prompt.is_snippet,
        tags=prompt.tags or [],
    )
    return RedirectResponse(url=f"/prompts/{prompt.id}", status_code=303)


@router.post("/prompts/{prompt_id}/labels")
def move_label_ui(
    prompt_id: int,
    request: Request,
    name: str = Form(...),
    version_number: int = Form(...),
    db: Session = Depends(get_db),
):
    redirect = _guard(request)
    if redirect:
        return redirect
    prompt = get_prompt(db, str(prompt_id))
    assign_label(db, prompt, name.strip(), version_number)
    db.commit()
    return RedirectResponse(url=f"/prompts/{prompt.id}?version={version_number}", status_code=303)


@router.get("/logs", response_class=HTMLResponse)
def logs_page(
    request: Request,
    q: Optional[str] = None,
    prompt: Optional[str] = None,
    status: Optional[str] = None,
    tag: Optional[str] = None,
    db: Session = Depends(get_db),
):
    redirect = _guard(request)
    if redirect:
        return redirect
    query = select(RequestLog).order_by(RequestLog.request_start_time.desc()).limit(200)
    if prompt:
        query = query.where(RequestLog.prompt_name == prompt)
    if status:
        query = query.where(RequestLog.status == status)
    rows = list(db.scalars(query))
    if q:
        needle = q.lower()
        rows = [
            row
            for row in rows
            if needle in (row.prompt_name or "").lower()
            or needle in (row.engine or "").lower()
            or needle in json.dumps(row.input_payload, default=str).lower()
            or needle in json.dumps(row.output_payload, default=str).lower()
        ]
    if tag:
        rows = [row for row in rows if tag in (row.tags or [])]
    items = []
    for row in rows:
        latency = None
        if row.request_start_time and row.request_end_time:
            latency = int((row.request_end_time - row.request_start_time).total_seconds() * 1000)
        items.append({"row": row, "latency": latency})
    return templates.TemplateResponse(
        "logs.html",
        _ctx(request, items=items, q=q or "", prompt=prompt or "", status=status or "", tag=tag or ""),
    )


@router.get("/logs/{request_id}", response_class=HTMLResponse)
def log_detail(request_id: int, request: Request, db: Session = Depends(get_db)):
    redirect = _guard(request)
    if redirect:
        return redirect
    row = db.get(RequestLog, request_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Request log not found")
    latency = None
    if row.request_start_time and row.request_end_time:
        latency = int((row.request_end_time - row.request_start_time).total_seconds() * 1000)
    return templates.TemplateResponse("log_detail.html", _ctx(request, row=row, latency=latency))


@router.get("/datasets", response_class=HTMLResponse)
def datasets_page(request: Request, db: Session = Depends(get_db)):
    redirect = _guard(request)
    if redirect:
        return redirect
    datasets = list(db.scalars(select(Dataset).order_by(Dataset.id.desc())))
    evals = list(db.scalars(select(EvalRun).order_by(EvalRun.id.desc()).limit(20)))
    prompts = list_prompts(db)
    return templates.TemplateResponse(
        "datasets.html",
        _ctx(request, datasets=datasets, evals=evals, prompts=prompts),
    )


@router.post("/datasets")
async def create_dataset_ui(request: Request, db: Session = Depends(get_db)):
    redirect = _guard(request)
    if redirect:
        return redirect
    form = await request.form()
    name = str(form.get("name") or "untitled")
    upload = form.get("file")
    dataset = Dataset(workspace_id=default_workspace(db).id, name=name)
    db.add(dataset)
    db.flush()
    if upload is not None and hasattr(upload, "read"):
        raw = (await upload.read()).decode("utf-8")
        reader = csv.DictReader(io.StringIO(raw))
        for index, row in enumerate(reader):
            db.add(DatasetRow(dataset_id=dataset.id, row_index=index, variables=dict(row), source_row_id=str(index)))
    db.commit()
    return RedirectResponse(url="/datasets", status_code=303)


@router.get("/datasets/{dataset_id}", response_class=HTMLResponse)
def dataset_detail(dataset_id: int, request: Request, db: Session = Depends(get_db)):
    redirect = _guard(request)
    if redirect:
        return redirect
    dataset = db.get(Dataset, dataset_id)
    if dataset is None:
        raise HTTPException(status_code=404, detail="Dataset not found")
    rows = list(db.scalars(select(DatasetRow).where(DatasetRow.dataset_id == dataset.id).order_by(DatasetRow.row_index)))
    return templates.TemplateResponse("dataset_detail.html", _ctx(request, dataset=dataset, rows=rows))


@router.post("/evals/run")
def run_eval_ui(
    request: Request,
    dataset_id: int = Form(...),
    prompt_name: str = Form(...),
    label: str = Form(""),
    expected_key: str = Form("expected"),
    db: Session = Depends(get_db),
):
    redirect = _guard(request)
    if redirect:
        return redirect
    from app.api.datasets import EvalRequest, run_eval

    try:
        result = run_eval(
            EvalRequest(
                dataset_id=dataset_id,
                prompt_name=prompt_name,
                label=label or None,
                expected_key=expected_key or "expected",
            ),
            db=db,
            _="ui",
        )
    except HTTPException as exc:
        datasets = list(db.scalars(select(Dataset).order_by(Dataset.id.desc())))
        evals = list(db.scalars(select(EvalRun).order_by(EvalRun.id.desc()).limit(20)))
        prompts = list_prompts(db)
        return templates.TemplateResponse(
            "datasets.html",
            _ctx(request, datasets=datasets, evals=evals, prompts=prompts, error=exc.detail),
            status_code=exc.status_code,
        )
    return RedirectResponse(url=f"/evals/{result['id']}", status_code=303)


@router.get("/evals/{eval_id}", response_class=HTMLResponse)
def eval_detail(eval_id: int, request: Request, db: Session = Depends(get_db)):
    redirect = _guard(request)
    if redirect:
        return redirect
    from app.models import EvalRowResult

    run = db.get(EvalRun, eval_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Eval run not found")
    results = list(db.scalars(select(EvalRowResult).where(EvalRowResult.eval_run_id == run.id)))
    return templates.TemplateResponse("eval_detail.html", _ctx(request, run=run, results=results))


@router.get("/playground", response_class=HTMLResponse)
def playground(request: Request, prompt: Optional[str] = None, db: Session = Depends(get_db)):
    redirect = _guard(request)
    if redirect:
        return redirect
    prompts = list_prompts(db)
    selected = None
    variables: list[str] = []
    if prompt:
        try:
            selected = get_prompt(db, prompt)
            version = latest_version(db, selected)
            variables = extract_variables(version.prompt_template or {})
        except RegistryError:
            selected = None
    return templates.TemplateResponse(
        "playground.html",
        _ctx(request, prompts=prompts, selected=selected, variables=variables, result=None, error=None),
    )


@router.post("/playground", response_class=HTMLResponse)
async def playground_run(request: Request, db: Session = Depends(get_db)):
    redirect = _guard(request)
    if redirect:
        return redirect
    form = await request.form()
    prompt_name = str(form.get("prompt_name") or "")
    label = str(form.get("label") or "") or None
    version_raw = str(form.get("version") or "")
    version = int(version_raw) if version_raw.isdigit() else None
    prompts = list_prompts(db)
    selected = get_prompt(db, prompt_name)
    resolved = resolve_version(db, selected, version=version, label=label)
    variables = extract_variables(resolved.prompt_template or {})
    input_variables = {name: str(form.get(f"var_{name}") or "") for name in variables}
    error = None
    result = None
    if not get_settings().mode_b_enabled:
        error = (
            "Mode A (zero-custody) is active. Playground runs need a local provider key. "
            "Your applications can still fetch templates and log requests without keys on this server."
        )
    else:
        try:
            fetched = fetch_prompt(
                db,
                selected.prompt_name,
                version=resolved.number,
                input_variables=input_variables,
            )
            metadata = fetched.get("metadata") or {}
            model_meta = metadata.get("model") or {}
            provider = str(form.get("provider") or model_meta.get("provider") or (available_providers() or ["openai"])[0])
            model = str(form.get("model") or model_meta.get("name") or "")
            messages = to_openai_messages(fetched["prompt_template"])
            result = run_chat(provider, model, messages, model_meta.get("parameters") or {})
            result["rendered"] = fetched["prompt_template"]
            result["version"] = resolved.number
        except (ProviderError, RegistryError) as exc:
            error = str(exc)
    return templates.TemplateResponse(
        "playground.html",
        _ctx(
            request,
            prompts=prompts,
            selected=selected,
            variables=variables,
            result=result,
            error=error,
            input_variables=input_variables,
        ),
    )


def _build_template(template_type: str, template_format: str, body: str) -> dict[str, Any]:
    text = body.replace("\r\n", "\n")
    if template_type == "completion":
        return {
            "type": "completion",
            "content": [{"type": "text", "text": text}],
            "input_variables": extract_variables(
                {"type": "completion", "content": text, "template_format": template_format}
            ),
            "template_format": template_format,
        }
    # Chat editor: blank-line separated blocks, optional "role: text" prefix.
    messages = []
    current_role = "system"
    buf: list[str] = []

    def flush() -> None:
        nonlocal buf, current_role
        content = "\n".join(buf).strip()
        if content:
            messages.append({"role": current_role, "content": [{"type": "text", "text": content}]})
        buf = []

    for line in text.split("\n"):
        lowered = line.lower()
        if lowered.startswith("system:") or lowered.startswith("user:") or lowered.startswith("assistant:"):
            flush()
            current_role, rest = line.split(":", 1)
            current_role = current_role.strip().lower()
            buf = [rest.lstrip()]
        else:
            buf.append(line)
    flush()
    if not messages:
        messages = [{"role": "user", "content": [{"type": "text", "text": text}]}]
    dummy = {"type": "chat", "messages": messages, "template_format": template_format}
    return {
        "type": "chat",
        "messages": messages,
        "input_variables": extract_variables(dummy),
        "template_format": template_format,
    }


def _diff_text(left: str, right: str) -> str:
    return "\n".join(
        difflib.unified_diff(
            left.splitlines(),
            right.splitlines(),
            fromfile="compare",
            tofile="selected",
            lineterm="",
        )
    )
