from pathlib import Path

from sqlalchemy import func, select

from app.models import Dataset, PromptLabel, PromptRegistry, PromptVersion, RequestLog
from importer.cli import main
from importer.engine import run_import
from tests.helpers import build_export_zip


def test_dry_run_reads_zip_without_writing(tmp_path, db_session, capsys):
    export = build_export_zip(tmp_path / "promptlayer-export.zip")
    code = main(["--dry-run", str(export)])
    assert code == 0
    output = capsys.readouterr().out
    assert "Dry run" in output
    assert "prompt versions" in output
    assert db_session.scalar(select(func.count()).select_from(PromptRegistry)) == 0


def test_zip_round_trip_labels_snippets_colon_payloads_and_idempotency(tmp_path, client, api_headers, db_session):
    export = build_export_zip(tmp_path / "promptlayer-export.zip")
    report = run_import(export)
    db_session.expire_all()
    text = report.render()
    assert "Import complete" in text
    assert report.unresolved_snippets
    assert any("missing_piece" in item for item in report.unresolved_snippets)
    assert report.media_urls == ["https://cdn.example.com/export/image-1.png"]

    prompt = db_session.scalar(select(PromptRegistry).where(PromptRegistry.prompt_name == "Support router"))
    assert prompt is not None
    versions = list(db_session.scalars(select(PromptVersion).where(PromptVersion.prompt_id == prompt.id)))
    assert {version.number for version in versions} == {1, 2}

    production = db_session.scalar(
        select(PromptLabel).where(PromptLabel.prompt_id == prompt.id, PromptLabel.name == "production")
    )
    candidate = db_session.scalar(
        select(PromptLabel).where(PromptLabel.prompt_id == prompt.id, PromptLabel.name == "candidate")
    )
    v1 = next(version for version in versions if version.number == 1)
    v2 = next(version for version in versions if version.number == 2)
    assert production.prompt_version_id == v1.id
    assert candidate.prompt_version_id == v2.id
    assert v2.prompt_template["template_format"] == "jinja2"

    fetched = client.post(
        "/prompt-templates/Support router",
        headers=api_headers,
        json={"label": "production", "input_variables": {"ticket": "I was charged twice."}},
    )
    assert fetched.status_code == 200
    body = fetched.json()
    assert body["version"] == 1
    rendered = str(body["prompt_template"])
    assert "Always be concise." in rendered
    assert "I was charged twice." in rendered
    assert "@@@" not in rendered

    logs = list(db_session.scalars(select(RequestLog)))
    assert len(logs) == 2
    payload_log = next(log for log in logs if log.source_request_id == "101")
    assert payload_log.prompt_input_variables["ticket"] == "I was charged twice."

    datasets = list(db_session.scalars(select(Dataset)))
    assert len(datasets) == 1

    second = run_import(export)
    db_session.expire_all()
    assert second.counts["prompt versions"] == 0
    assert second.counts["prompt versions skipped (already imported)"] >= 3
    assert db_session.scalar(select(func.count()).select_from(PromptVersion)) == 4
    assert db_session.scalar(select(func.count()).select_from(RequestLog)) == 2


def test_import_flags_only_since_limit_workspace(tmp_path, db_session):
    export = build_export_zip(tmp_path / "promptlayer-export.zip")
    run_import(export, only="prompts,datasets")
    db_session.expire_all()
    assert db_session.scalar(select(func.count()).select_from(RequestLog)) == 0
    assert db_session.scalar(select(func.count()).select_from(PromptRegistry)) >= 2

    from datetime import datetime, timezone

    run_import(export, only="logs", since=datetime(2026, 11, 1, tzinfo=timezone.utc), limit=1)
    db_session.expire_all()
    logs = list(db_session.scalars(select(RequestLog)))
    assert len(logs) == 1
    assert logs[0].source_request_id == "202"

    empty = run_import(export, workspace="999", dry_run=True)
    assert empty.counts["prompts"] == 0
