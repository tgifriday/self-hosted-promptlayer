import csv
import io
import json
import zipfile
from pathlib import Path


def build_export_zip(path: Path) -> Path:
    versions = io.StringIO()
    writer = csv.DictWriter(
        versions,
        fieldnames=[
            "workspace_id",
            "prompt_id",
            "prompt_name",
            "version_id",
            "version",
            "archived",
            "is_snippet",
            "is_latest_active",
            "prompt_template_json",
            "model_json",
            "metadata_json",
            "release_labels_json",
            "snippet_references_json",
            "commit_message",
        ],
    )
    writer.writeheader()
    writer.writerow(
        {
            "workspace_id": "7",
            "prompt_id": "42",
            "prompt_name": "routing_rules",
            "version_id": "100",
            "version": "1",
            "archived": "false",
            "is_snippet": "true",
            "is_latest_active": "true",
            "prompt_template_json": json.dumps(
                {
                    "type": "completion",
                    "template_format": "f-string",
                    "content": [{"type": "text", "text": "Always be concise."}],
                }
            ),
            "model_json": "",
            "metadata_json": "{}",
            "release_labels_json": "[]",
            "snippet_references_json": "[]",
            "commit_message": "snippet",
        }
    )
    writer.writerow(
        {
            "workspace_id": "7",
            "prompt_id": "43",
            "prompt_name": "Support router",
            "version_id": "101",
            "version": "1",
            "archived": "false",
            "is_snippet": "false",
            "is_latest_active": "false",
            "prompt_template_json": json.dumps(
                {
                    "type": "chat",
                    "template_format": "f-string",
                    "messages": [
                        {
                            "role": "system",
                            "content": [
                                {
                                    "type": "text",
                                    "text": "Classify the ticket.\n@@@routing_rules@@@",
                                }
                            ],
                        },
                        {"role": "user", "content": [{"type": "text", "text": "{ticket}"}]},
                    ],
                    "input_variables": ["ticket"],
                }
            ),
            "model_json": json.dumps({"provider": "openai", "name": "gpt-4o-mini"}),
            "metadata_json": json.dumps({"model": {"provider": "openai", "name": "gpt-4o-mini"}}),
            "release_labels_json": json.dumps(["production"]),
            "snippet_references_json": json.dumps([{"name": "routing_rules"}]),
            "commit_message": "production baseline\nkeep this multiline cell",
        }
    )
    writer.writerow(
        {
            "workspace_id": "7",
            "prompt_id": "43",
            "prompt_name": "Support router",
            "version_id": "102",
            "version": "2",
            "archived": "false",
            "is_snippet": "false",
            "is_latest_active": "true",
            "prompt_template_json": json.dumps(
                {
                    "type": "chat",
                    "template_format": "jinja2",
                    "messages": [
                        {
                            "role": "system",
                            "content": [
                                {
                                    "type": "text",
                                    "text": "Return billing or technical.\n@@@routing_rules@@@",
                                }
                            ],
                        },
                        {"role": "user", "content": [{"type": "text", "text": "{{ ticket }}"}]},
                    ],
                    "input_variables": ["ticket"],
                }
            ),
            "model_json": json.dumps({"provider": "openai", "name": "gpt-4o-mini"}),
            "metadata_json": "{}",
            "release_labels_json": json.dumps(["candidate"]),
            "snippet_references_json": json.dumps([{"name": "routing_rules"}]),
            "commit_message": "candidate wording",
        }
    )
    writer.writerow(
        {
            "workspace_id": "7",
            "prompt_id": "99",
            "prompt_name": "Broken prompt",
            "version_id": "199",
            "version": "1",
            "archived": "false",
            "is_snippet": "false",
            "is_latest_active": "true",
            "prompt_template_json": json.dumps(
                {
                    "type": "completion",
                    "template_format": "f-string",
                    "content": [{"type": "text", "text": "@@@missing_piece@@@"}],
                }
            ),
            "model_json": "",
            "metadata_json": "{}",
            "release_labels_json": "[]",
            "snippet_references_json": json.dumps([{"name": "missing_piece"}]),
            "commit_message": "unresolved snippet",
        }
    )

    logs = io.StringIO()
    log_writer = csv.DictWriter(
        logs,
        fieldnames=[
            "id",
            "workspace_id",
            "prompt_id",
            "prompt_version_number",
            "request_start_time",
            "request_end_time",
            "engine",
            "provider_type",
            "status",
            "input_tokens",
            "output_tokens",
            "price",
            "tags",
            "score",
        ],
    )
    log_writer.writeheader()
    log_writer.writerow(
        {
            "id": "101",
            "workspace_id": "7",
            "prompt_id": "43",
            "prompt_version_number": "1",
            "request_start_time": "2026-10-02T10:00:00Z",
            "request_end_time": "2026-10-02T10:00:01Z",
            "engine": "gpt-4o-mini",
            "provider_type": "openai",
            "status": "SUCCESS",
            "input_tokens": "11",
            "output_tokens": "2",
            "price": "0.0001",
            "tags": json.dumps(["support"]),
            "score": "100",
        }
    )
    log_writer.writerow(
        {
            "id": "202",
            "workspace_id": "7",
            "prompt_id": "43",
            "prompt_version_number": "2",
            "request_start_time": "2026-11-02T10:00:00Z",
            "request_end_time": "2026-11-02T10:00:01Z",
            "engine": "gpt-4o-mini",
            "provider_type": "openai",
            "status": "SUCCESS",
            "input_tokens": "12",
            "output_tokens": "2",
            "price": "0.0001",
            "tags": json.dumps(["support"]),
            "score": "0",
        }
    )

    datasets = [
        {"id": 9, "workspace_id": 7, "name": "Ticket checks", "dataset_group_id": 3, "version_number": 1}
    ]
    dataset_rows = [
        {"id": 1, "dataset_id": 9, "workspace_id": 7, "variables": {"ticket": "I was charged twice.", "expected": "billing"}},
        {"id": 2, "dataset_id": 9, "workspace_id": 7, "variables": {"ticket": "The app crashes.", "expected": "technical"}},
    ]

    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("manifest.json", json.dumps({"email": "ops@example.com", "exported_at_utc": "2026-12-22T00:00:00Z"}))
        archive.writestr("prompts/prompt_versions.csv", versions.getvalue())
        archive.writestr("request-logs/request_logs.csv", logs.getvalue())
        archive.writestr("datasets/datasets.json", json.dumps(datasets))
        archive.writestr("datasets/dataset_rows.json", json.dumps(dataset_rows))
        archive.writestr(
            "request-logs/payloads/id:000000000101.json",
            json.dumps(
                {
                    "function_kwargs": {"messages": [{"role": "user", "content": "I was charged twice."}]},
                    "request_response": {"choices": [{"message": {"content": "billing"}}]},
                    "prompt_input_variables": {"ticket": "I was charged twice."},
                }
            ),
        )
        archive.writestr(
            "request-logs/media_refs.json",
            json.dumps([{"url": "https://cdn.example.com/export/image-1.png"}]),
        )
    return path
