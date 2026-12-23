from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import require_api_key
from app.config import get_settings
from app.db import get_db
from app.models import Dataset, DatasetRow, EvalRowResult, EvalRun, RequestLog
from app.providers import ProviderError, run_chat
from app.registry import RegistryError, default_workspace, fetch_prompt, get_prompt, resolve_version
from app.rendering import to_openai_messages

router = APIRouter()


class DatasetCreate(BaseModel):
    name: str
    rows: Optional[list[dict[str, Any]]] = None


class EvalRequest(BaseModel):
    dataset_id: int
    prompt_name: str
    label: Optional[str] = None
    version: Optional[int] = None
    expected_key: Optional[str] = "expected"
    provider: Optional[str] = None
    model: Optional[str] = None


@router.get("/api/datasets")
def list_datasets(
    db: Session = Depends(get_db),
    _: str = Depends(require_api_key),
) -> dict[str, Any]:
    datasets = list(db.scalars(select(Dataset).order_by(Dataset.id.desc())))
    items = []
    for dataset in datasets:
        count = len(dataset.rows)
        items.append(
            {
                "id": dataset.id,
                "name": dataset.name,
                "row_count": count,
                "version_number": dataset.version_number,
            }
        )
    return {"items": items, "mode_b": get_settings().mode_b_enabled}


@router.post("/api/datasets")
def create_dataset(
    body: DatasetCreate,
    db: Session = Depends(get_db),
    _: str = Depends(require_api_key),
) -> dict[str, Any]:
    dataset = Dataset(workspace_id=default_workspace(db).id, name=body.name)
    db.add(dataset)
    db.flush()
    for index, row in enumerate(body.rows or []):
        db.add(DatasetRow(dataset_id=dataset.id, row_index=index, variables=row, source_row_id=str(index)))
    db.commit()
    db.refresh(dataset)
    return {"id": dataset.id, "name": dataset.name, "row_count": len(body.rows or [])}


@router.get("/api/datasets/{dataset_id}")
def get_dataset(
    dataset_id: int,
    db: Session = Depends(get_db),
    _: str = Depends(require_api_key),
) -> dict[str, Any]:
    dataset = db.get(Dataset, dataset_id)
    if dataset is None:
        raise HTTPException(status_code=404, detail="Dataset not found")
    rows = list(db.scalars(select(DatasetRow).where(DatasetRow.dataset_id == dataset.id).order_by(DatasetRow.row_index)))
    return {
        "id": dataset.id,
        "name": dataset.name,
        "rows": [{"id": row.id, "row_index": row.row_index, "variables": row.variables} for row in rows],
    }


@router.post("/api/evals/run")
def run_eval(
    body: EvalRequest,
    db: Session = Depends(get_db),
    _: str = Depends(require_api_key),
) -> dict[str, Any]:
    settings = get_settings()
    if not settings.mode_b_enabled:
        raise HTTPException(
            status_code=409,
            detail=(
                "Mode A (zero-custody) is active. Dataset eval runs need a local provider key. "
                "Set OPENAI_API_KEY, ANTHROPIC_API_KEY, or GEMINI_API_KEY in .env to enable Mode B."
            ),
        )
    dataset = db.get(Dataset, body.dataset_id)
    if dataset is None:
        raise HTTPException(status_code=404, detail="Dataset not found")
    try:
        prompt = get_prompt(db, body.prompt_name)
        version = resolve_version(db, prompt, version=body.version, label=body.label)
    except RegistryError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    rows = list(db.scalars(select(DatasetRow).where(DatasetRow.dataset_id == dataset.id).order_by(DatasetRow.row_index)))
    run = EvalRun(
        workspace_id=default_workspace(db).id,
        dataset_id=dataset.id,
        prompt_id=prompt.id,
        prompt_version_number=version.number,
        status="running",
    )
    db.add(run)
    db.flush()

    passed = 0
    failed = 0
    errors = 0
    for row in rows:
        variables = row.variables or {}
        expected = None
        if body.expected_key and body.expected_key in variables:
            expected = str(variables.get(body.expected_key))
        input_variables = {k: v for k, v in variables.items() if k != body.expected_key}
        try:
            fetched = fetch_prompt(
                db,
                prompt.prompt_name,
                version=version.number,
                input_variables={k: str(v) for k, v in input_variables.items()},
            )
            metadata = fetched.get("metadata") or {}
            model_meta = metadata.get("model") or {}
            provider = body.provider or model_meta.get("provider") or "openai"
            model = body.model or model_meta.get("name") or ""
            messages = to_openai_messages(fetched["prompt_template"])
            result = run_chat(provider, model, messages, model_meta.get("parameters") or {})
            text = (result.get("text") or "").strip()
            ok = None if expected is None else text.lower() == expected.strip().lower()
            if ok is True:
                passed += 1
            elif ok is False:
                failed += 1
            log = RequestLog(
                workspace_id=default_workspace(db).id,
                prompt_id=prompt.id,
                prompt_name=prompt.prompt_name,
                prompt_version_number=version.number,
                engine=result.get("model"),
                provider=result.get("provider"),
                status="SUCCESS",
                input_tokens=result.get("input_tokens"),
                output_tokens=result.get("output_tokens"),
                input_payload={"type": "chat", "messages": messages},
                output_payload={"type": "chat", "messages": [{"role": "assistant", "content": text}]},
                tags=["eval"],
                prompt_input_variables=input_variables,
            )
            db.add(log)
            db.flush()
            db.add(
                EvalRowResult(
                    eval_run_id=run.id,
                    dataset_row_id=row.id,
                    output_text=text,
                    expected=expected,
                    passed=ok,
                    request_log_id=log.id,
                )
            )
        except (ProviderError, RegistryError, Exception) as exc:
            errors += 1
            db.add(
                EvalRowResult(
                    eval_run_id=run.id,
                    dataset_row_id=row.id,
                    expected=expected,
                    passed=False,
                    error_message=str(exc),
                )
            )
    evaluated = passed + failed
    run.status = "completed"
    run.summary = {
        "passed": passed,
        "failed": failed,
        "errors": errors,
        "evaluated": evaluated,
        "total": len(rows),
        "score": f"{passed} of {evaluated} correct" if evaluated else "0 of 0 correct",
    }
    db.commit()
    return {"id": run.id, "status": run.status, "summary": run.summary}


@router.get("/api/evals/{eval_id}")
def get_eval(
    eval_id: int,
    db: Session = Depends(get_db),
    _: str = Depends(require_api_key),
) -> dict[str, Any]:
    run = db.get(EvalRun, eval_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Eval run not found")
    results = list(db.scalars(select(EvalRowResult).where(EvalRowResult.eval_run_id == run.id)))
    return {
        "id": run.id,
        "status": run.status,
        "summary": run.summary,
        "rows": [
            {
                "dataset_row_id": row.dataset_row_id,
                "output_text": row.output_text,
                "expected": row.expected,
                "passed": row.passed,
                "error_message": row.error_message,
            }
            for row in results
        ],
    }
