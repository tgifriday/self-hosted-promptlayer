from datetime import datetime
from typing import Any, Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class Workspace(Base):
    __tablename__ = "workspaces"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False, default="default")
    source_workspace_id: Mapped[Optional[str]] = mapped_column(String(64), unique=True)


class PromptRegistry(Base):
    __tablename__ = "prompt_registry"
    __table_args__ = (UniqueConstraint("workspace_id", "prompt_name", name="uq_prompt_workspace_name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id"), nullable=False, index=True)
    prompt_name: Mapped[str] = mapped_column(String(512), nullable=False, index=True)
    is_snippet: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    tags: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, default=list)
    folder_id: Mapped[Optional[int]] = mapped_column(Integer)
    deleted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    source_prompt_id: Mapped[Optional[str]] = mapped_column(String(64), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    versions: Mapped[list["PromptVersion"]] = relationship(back_populates="prompt")
    labels: Mapped[list["PromptLabel"]] = relationship(back_populates="prompt")


class PromptVersion(Base):
    __tablename__ = "prompt_versions"
    __table_args__ = (UniqueConstraint("prompt_id", "number", name="uq_prompt_version_number"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    prompt_id: Mapped[int] = mapped_column(ForeignKey("prompt_registry.id"), nullable=False, index=True)
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    prompt_template: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    model_json: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB)
    metadata_json: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB)
    commit_message: Mapped[Optional[str]] = mapped_column(String(255))
    parent_version_id: Mapped[Optional[int]] = mapped_column(Integer)
    archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    source_version_id: Mapped[Optional[str]] = mapped_column(String(64), unique=True)
    snippet_references_json: Mapped[Optional[Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    prompt: Mapped[PromptRegistry] = relationship(back_populates="versions")


class PromptLabel(Base):
    __tablename__ = "prompt_labels"
    __table_args__ = (UniqueConstraint("prompt_id", "name", name="uq_prompt_label_name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    prompt_id: Mapped[int] = mapped_column(ForeignKey("prompt_registry.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    prompt_version_id: Mapped[int] = mapped_column(ForeignKey("prompt_versions.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    prompt: Mapped[PromptRegistry] = relationship(back_populates="labels")
    version: Mapped[PromptVersion] = relationship()


class RequestLog(Base):
    __tablename__ = "request_logs_v2"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id"), nullable=False, index=True)
    prompt_id: Mapped[Optional[int]] = mapped_column(ForeignKey("prompt_registry.id"), index=True)
    prompt_name: Mapped[Optional[str]] = mapped_column(String(512), index=True)
    prompt_version_number: Mapped[Optional[int]] = mapped_column(Integer)
    span_id: Mapped[Optional[str]] = mapped_column(String(64), index=True)
    trace_id: Mapped[Optional[str]] = mapped_column(String(64), index=True)
    request_start_time: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), index=True)
    request_end_time: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    engine: Mapped[Optional[str]] = mapped_column(String(255))
    provider: Mapped[Optional[str]] = mapped_column(String(64))
    api_type: Mapped[Optional[str]] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="SUCCESS")
    error_type: Mapped[Optional[str]] = mapped_column(String(64))
    error_message: Mapped[Optional[str]] = mapped_column(String(1024))
    input_tokens: Mapped[Optional[int]] = mapped_column(Integer)
    output_tokens: Mapped[Optional[int]] = mapped_column(Integer)
    price: Mapped[Optional[float]] = mapped_column(Float)
    score: Mapped[Optional[float]] = mapped_column(Float)
    function_name: Mapped[Optional[str]] = mapped_column(String(255))
    input_payload: Mapped[Optional[Any]] = mapped_column(JSONB)
    output_payload: Mapped[Optional[Any]] = mapped_column(JSONB)
    parameters: Mapped[Optional[Any]] = mapped_column(JSONB)
    tags: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, default=list)
    metadata_json: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB)
    prompt_input_variables: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB)
    source_request_id: Mapped[Optional[str]] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Span(Base):
    __tablename__ = "spans"
    __table_args__ = (UniqueConstraint("workspace_id", "span_id", name="uq_workspace_span"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id"), nullable=False, index=True)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    span_id: Mapped[str] = mapped_column(String(64), nullable=False)
    parent_id: Mapped[Optional[str]] = mapped_column(String(64))
    name: Mapped[Optional[str]] = mapped_column(String(255))
    start: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    end: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    attributes: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB)


class Dataset(Base):
    __tablename__ = "datasets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    source_dataset_id: Mapped[Optional[str]] = mapped_column(String(64), unique=True)
    source_group_id: Mapped[Optional[str]] = mapped_column(String(64))
    version_number: Mapped[Optional[int]] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    rows: Mapped[list["DatasetRow"]] = relationship(back_populates="dataset")


class DatasetRow(Base):
    __tablename__ = "dataset_rows"
    __table_args__ = (UniqueConstraint("dataset_id", "source_row_id", name="uq_dataset_source_row"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    dataset_id: Mapped[int] = mapped_column(ForeignKey("datasets.id"), nullable=False, index=True)
    row_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    variables: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    source_row_id: Mapped[Optional[str]] = mapped_column(String(64))

    dataset: Mapped[Dataset] = relationship(back_populates="rows")


class EvalRun(Base):
    __tablename__ = "eval_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id"), nullable=False)
    dataset_id: Mapped[int] = mapped_column(ForeignKey("datasets.id"), nullable=False)
    prompt_id: Mapped[int] = mapped_column(ForeignKey("prompt_registry.id"), nullable=False)
    prompt_version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="completed")
    summary: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class EvalRowResult(Base):
    __tablename__ = "eval_row_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    eval_run_id: Mapped[int] = mapped_column(ForeignKey("eval_runs.id"), nullable=False, index=True)
    dataset_row_id: Mapped[int] = mapped_column(ForeignKey("dataset_rows.id"), nullable=False)
    output_text: Mapped[Optional[str]] = mapped_column(Text)
    expected: Mapped[Optional[str]] = mapped_column(Text)
    passed: Mapped[Optional[bool]] = mapped_column(Boolean)
    error_message: Mapped[Optional[str]] = mapped_column(Text)
    latency_ms: Mapped[Optional[int]] = mapped_column(Integer)
    request_log_id: Mapped[Optional[int]] = mapped_column(BigInteger)
