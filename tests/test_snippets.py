def test_snippet_resolution_and_pinned_versions(client, api_headers):
    client.post(
        "/rest/prompt-templates",
        headers=api_headers,
        json={
            "prompt_template": {"prompt_name": "routing_rules", "is_snippet": True},
            "prompt_version": {
                "prompt_template": {
                    "type": "completion",
                    "template_format": "f-string",
                    "content": [{"type": "text", "text": "RULES v1"}],
                },
                "commit_message": "snippet v1",
            },
        },
    )
    client.post(
        "/rest/prompt-templates",
        headers=api_headers,
        json={
            "prompt_template": {"prompt_name": "routing_rules"},
            "prompt_version": {
                "prompt_template": {
                    "type": "completion",
                    "template_format": "f-string",
                    "content": [{"type": "text", "text": "RULES v2"}],
                },
                "commit_message": "snippet v2",
            },
            "release_labels": ["production"],
        },
    )
    client.post(
        "/rest/prompt-templates",
        headers=api_headers,
        json={
            "prompt_template": {"prompt_name": "router"},
            "prompt_version": {
                "prompt_template": {
                    "type": "chat",
                    "template_format": "f-string",
                    "messages": [
                        {
                            "role": "system",
                            "content": [
                                {
                                    "type": "text",
                                    "text": "Use @@@routing_rules@@@ then @@@routing_rules@version_number:1@@@",
                                }
                            ],
                        },
                        {"role": "user", "content": [{"type": "text", "text": "{ticket}"}]},
                    ],
                    "input_variables": ["ticket"],
                }
            },
        },
    )
    fetched = client.post(
        "/prompt-templates/router",
        headers=api_headers,
        json={"input_variables": {"ticket": "hello"}},
    )
    assert fetched.status_code == 200
    text = fetched.json()["prompt_template"]["messages"][0]["content"][0]["text"]
    assert "RULES v2" in text
    assert "RULES v1" in text
    assert "@@@" not in text
    assert fetched.json()["prompt_template"]["messages"][1]["content"][0]["text"] == "hello"


def test_missing_snippet_is_an_error(client, api_headers):
    client.post(
        "/rest/prompt-templates",
        headers=api_headers,
        json={
            "prompt_template": {"prompt_name": "broken"},
            "prompt_version": {
                "prompt_template": {
                    "type": "completion",
                    "content": [{"type": "text", "text": "@@@missing_snippet@@@"}],
                    "template_format": "f-string",
                }
            },
        },
    )
    response = client.post("/prompt-templates/broken", headers=api_headers, json={})
    assert response.status_code == 400
    assert "missing_snippet" in response.json()["detail"]
