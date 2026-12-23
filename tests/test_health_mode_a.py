def test_healthz_reports_db_without_provider_keys(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["db"] == "connected"
    assert body["mode"] == "A"
    assert body["provider_keys_configured"] is False


def test_mode_a_starts_and_serves_registry_without_provider_keys(client, api_headers):
    created = client.post(
        "/rest/prompt-templates",
        headers=api_headers,
        json={
            "prompt_template": {"prompt_name": "hello"},
            "prompt_version": {
                "prompt_template": {
                    "type": "completion",
                    "content": [{"type": "text", "text": "Hi {name}"}],
                    "template_format": "f-string",
                    "input_variables": ["name"],
                }
            },
        },
    )
    assert created.status_code == 200
    fetched = client.post(
        "/prompt-templates/hello",
        headers=api_headers,
        json={"input_variables": {"name": "Ada"}},
    )
    assert fetched.status_code == 200
    assert "Ada" in str(fetched.json()["prompt_template"])


def test_eval_run_is_gated_in_mode_a(client, api_headers):
    dataset = client.post(
        "/api/datasets",
        headers=api_headers,
        json={"name": "tickets", "rows": [{"ticket": "x", "expected": "billing"}]},
    )
    assert dataset.status_code == 200
    response = client.post(
        "/api/evals/run",
        headers=api_headers,
        json={"dataset_id": dataset.json()["id"], "prompt_name": "missing"},
    )
    assert response.status_code == 409
    assert "Mode A" in response.json()["detail"]
