CHAT_V1 = {
    "type": "chat",
    "messages": [
        {"role": "system", "content": [{"type": "text", "text": "Route the ticket."}]},
        {"role": "user", "content": [{"type": "text", "text": "{ticket}"}]},
    ],
    "input_variables": ["ticket"],
    "template_format": "f-string",
}

CHAT_V2 = {
    "type": "chat",
    "messages": [
        {"role": "system", "content": [{"type": "text", "text": "Return billing or technical."}]},
        {"role": "user", "content": [{"type": "text", "text": "{ticket}"}]},
    ],
    "input_variables": ["ticket"],
    "template_format": "f-string",
}


def publish(client, headers, name, template, labels=None, commit="save"):
    return client.post(
        "/rest/prompt-templates",
        headers=headers,
        json={
            "prompt_template": {"prompt_name": name, "tags": ["support"]},
            "prompt_version": {
                "prompt_template": template,
                "commit_message": commit,
                "metadata": {"model": {"provider": "openai", "name": "gpt-4o-mini"}},
            },
            "release_labels": labels,
        },
    )


def test_publish_creates_immutable_versions_and_labels(client, api_headers):
    first = publish(client, api_headers, "Support router", CHAT_V1, labels=["production"], commit="v1")
    assert first.status_code == 200
    assert first.json()["version_number"] == 1

    second = publish(client, api_headers, "Support router", CHAT_V2, labels=["candidate"], commit="v2")
    assert second.status_code == 200
    assert second.json()["version_number"] == 2

    production = client.post(
        "/prompt-templates/Support router",
        headers=api_headers,
        json={"label": "production", "input_variables": {"ticket": "I was charged twice."}},
    )
    assert production.status_code == 200
    body = production.json()
    assert body["version"] == 1
    assert "I was charged twice." in str(body["prompt_template"])
    assert body["llm_kwargs"]["messages"][1]["content"] == "I was charged twice."

    latest = client.post("/prompt-templates/Support router", headers=api_headers, json={})
    assert latest.json()["version"] == 2

    moved = client.post(
        f"/prompts/{first.json()['id']}/label",
        headers=api_headers,
        json={"name": "production", "prompt_version_number": 2},
    )
    assert moved.status_code == 200
    after = client.post(
        "/prompt-templates/Support router",
        headers=api_headers,
        json={"label": "production"},
    )
    assert after.json()["version"] == 2

    rolled = client.patch(
        f"/prompt-labels/{moved.json()['id']}",
        headers=api_headers,
        json={"prompt_version_number": 1},
    )
    assert rolled.status_code == 200
    restored = client.post(
        "/prompt-templates/Support router",
        headers=api_headers,
        json={"label": "production"},
    )
    assert restored.json()["version"] == 1


def test_unknown_label_does_not_fall_back_to_latest(client, api_headers):
    publish(client, api_headers, "Support router", CHAT_V1, labels=["production"])
    response = client.post(
        "/prompt-templates/Support router",
        headers=api_headers,
        json={"label": "does-not-exist"},
    )
    assert response.status_code == 404


def test_api_requires_key(client):
    response = client.post("/prompt-templates/Support router", json={})
    assert response.status_code == 401
