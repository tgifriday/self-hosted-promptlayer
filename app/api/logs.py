from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import require_api_key
from app.db import get_db
from app.models import PromptRegistry, RequestLog, Span
from app.registry import default_workspace, get_prompt
from app.timeutil import parse_timestamp

router = APIRouter()


class LogRequestBody(BaseModel):
    provider: str
    model: str
    input: Any
    output: Any
    request_start_time: Any
    request_end_time: Any
    parameters: Optional[dict[str, Any]] = None
    tags: Optional[list[str]] = None
    metadata: Optional[dict[str, Any]] = None
    prompt_name: Optional[str] = None
    prompt_id: Optional[int] = None
    prompt_version_number: Optional[int] = Field(default=None, gt=0)
    prompt_input_variables: Optional[dict[str, Any]] = None
    input_tokens: Optional[int] = 0
    output_tokens: Optional[int] = 0
    price: Optional[float] = 0
    cost: Optional[float] = None
    function_name: Optional[str] = ""
    score: Optional[float] = 0
    api_type: Optional[str] = None
    status: Optional[str] = "SUCCESS"
    error_type: Optional[str] = None
    error_message: Optional[str] = None
    span_id: Optional[str] = None
    trace_id: Optional[str] = None
    request_id: Optional[str] = None


@router.post("/log-request", status_code=201)
def log_request(
    body: LogRequestBody,
    db: Session = Depends(get_db),
    _: str = Depends(require_api_key),
) -> dict[str, Any]:
    workspace = default_workspace(db)
    prompt = None
    if body.prompt_id:
        prompt = db.get(PromptRegistry, body.prompt_id)
    elif body.prompt_name:
        try:
            prompt = get_prompt(db, body.prompt_name)
        except Exception:
            prompt = None
    start = parse_timestamp(body.request_start_time)
    end = parse_timestamp(body.request_end_time)
    if start is None or end is None:
        raise HTTPException(status_code=400, detail="request_start_time and request_end_time are required")
    price = body.price if body.cost is None else body.cost
    row = RequestLog(
        workspace_id=workspace.id,
        prompt_id=prompt.id if prompt else body.prompt_id,
        prompt_name=body.prompt_name or (prompt.prompt_name if prompt else None),
        prompt_version_number=body.prompt_version_number,
        span_id=body.span_id,
        trace_id=body.trace_id,
        request_start_time=start,
        request_end_time=end,
        engine=body.model,
        provider=body.provider,
        api_type=body.api_type,
        status=body.status or "SUCCESS",
        error_type=body.error_type,
        error_message=body.error_message,
        input_tokens=body.input_tokens,
        output_tokens=body.output_tokens,
        price=price,
        score=body.score,
        function_name=body.function_name,
        input_payload=body.input,
        output_payload=body.output,
        parameters=body.parameters,
        tags=body.tags or [],
        metadata_json=body.metadata,
        prompt_input_variables=body.prompt_input_variables or {},
        source_request_id=body.request_id,
    )
    db.add(row)
    db.flush()
    if body.span_id and body.trace_id:
        existing = db.scalar(
            select(Span).where(Span.workspace_id == workspace.id, Span.span_id == body.span_id)
        )
        if existing is None:
            db.add(
                Span(
                    workspace_id=workspace.id,
                    trace_id=body.trace_id,
                    span_id=body.span_id,
                    name=body.prompt_name or body.function_name or body.model,
                    start=start,
                    end=end,
                    attributes={"request_log_id": row.id, "provider": body.provider},
                )
            )
    db.commit()
    db.refresh(row)
    prompt_version = None
    if prompt and body.prompt_version_number:
        prompt_version = {
            "prompt_name": prompt.prompt_name,
            "version_number": body.prompt_version_number,
        }
    return {
        "id": row.id,
        "prompt_version": prompt_version,
        "status": row.status,
        "error_type": row.error_type,
        "error_message": row.error_message,
    }


@router.get("/api/requests")
def list_requests(
    q: Optional[str] = None,
    prompt: Optional[str] = None,
    status: Optional[str] = None,
    tag: Optional[str] = None,
    limit: int = Query(default=50, le=200),
    offset: int = 0,
    db: Session = Depends(get_db),
    _: str = Depends(require_api_key),
) -> dict[str, Any]:
    query = select(RequestLog).order_by(RequestLog.request_start_time.desc())
    if prompt:
        query = query.where(RequestLog.prompt_name == prompt)
    if status:
        query = query.where(RequestLog.status == status)
    rows = list(db.scalars(query.offset(offset).limit(limit)))
    if q:
        needle = q.lower()
        rows = [
            row
            for row in rows
            if needle in (row.prompt_name or "").lower()
            or needle in (row.engine or "").lower()
            or needle in str(row.input_payload).lower()
            or needle in str(row.output_payload).lower()
        ]
    if tag:
        rows = [row for row in rows if tag in (row.tags or [])]
    return {"items": [_serialize_log(row) for row in rows]}


@router.get("/api/requests/{request_id}")
def get_request(
    request_id: int,
    db: Session = Depends(get_db),
    _: str = Depends(require_api_key),
) -> dict[str, Any]:
    row = db.get(RequestLog, request_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Request log not found")
    return _serialize_log(row, detail=True)


def _serialize_log(row: RequestLog, detail: bool = False) -> dict[str, Any]:
    latency_ms = None
    if row.request_start_time and row.request_end_time:
        latency_ms = int((row.request_end_time - row.request_start_time).total_seconds() * 1000)
    payload = {
        "id": row.id,
        "prompt_name": row.prompt_name,
        "prompt_version_number": row.prompt_version_number,
        "provider": row.provider,
        "model": row.engine,
        "status": row.status,
        "input_tokens": row.input_tokens,
        "output_tokens": row.output_tokens,
        "price": row.price,
        "score": row.score,
        "tags": row.tags or [],
        "latency_ms": latency_ms,
        "request_start_time": row.request_start_time.isoformat() if row.request_start_time else None,
        "trace_id": row.trace_id,
        "span_id": row.span_id,
    }
    if detail:
        payload.update(
            {
                "input": row.input_payload,
                "output": row.output_payload,
                "metadata": row.metadata_json,
                "prompt_input_variables": row.prompt_input_variables,
                "parameters": row.parameters,
                "error_type": row.error_type,
                "error_message": row.error_message,
            }
        )
    return payload
