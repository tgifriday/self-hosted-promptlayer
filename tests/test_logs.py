import time


def test_log_request_round_trip(client, api_headers):
    client.post(
        "/rest/prompt-templates",
        headers=api_headers,
        json={
            "prompt_template": {"prompt_name": "support-reply"},
            "prompt_version": {
                "prompt_template": {
                    "type": "chat",
                    "messages": [
                        {"role": "user", "content": [{"type": "text", "text": "{customer_message}"}]}
                    ],
                    "template_format": "f-string",
                    "input_variables": ["customer_message"],
                }
            },
            "release_labels": ["prod"],
        },
    )
    started = time.time()
    ended = started + 0.25
    logged = client.post(
        "/log-request",
        headers=api_headers,
        json={
            "provider": "openai",
            "model": "gpt-4o-mini",
            "input": {"type": "chat", "messages": [{"role": "user", "content": "hello"}]},
            "output": {
                "type": "chat",
                "messages": [{"role": "assistant", "content": "hi there"}],
            },
            "request_start_time": started,
            "request_end_time": ended,
            "prompt_name": "support-reply",
            "prompt_version_number": 1,
            "prompt_input_variables": {"customer_message": "hello"},
            "input_tokens": 12,
            "output_tokens": 4,
            "tags": ["support"],
            "metadata": {"channel": "email"},
        },
    )
    assert logged.status_code == 201
    request_id = logged.json()["id"]
    listed = client.get("/api/requests", headers=api_headers, params={"prompt": "support-reply"})
    assert listed.status_code == 200
    assert listed.json()["items"][0]["id"] == request_id
    detail = client.get(f"/api/requests/{request_id}", headers=api_headers)
    body = detail.json()
    assert body["tags"] == ["support"]
    assert body["metadata"]["channel"] == "email"
    assert body["input_tokens"] == 12
    assert body["latency_ms"] >= 250
