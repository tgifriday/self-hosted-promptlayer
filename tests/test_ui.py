def test_ui_requires_login(client):
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/login")


def test_ui_login_and_registry(client, api_headers):
    client.post(
        "/rest/prompt-templates",
        headers=api_headers,
        json={
            "prompt_template": {"prompt_name": "Support router"},
            "prompt_version": {
                "prompt_template": {
                    "type": "completion",
                    "template_format": "f-string",
                    "content": [{"type": "text", "text": "Ticket: {ticket}"}],
                    "input_variables": ["ticket"],
                }
            },
            "release_labels": ["production"],
        },
    )
    denied = client.post("/login", data={"api_key": "wrong", "next": "/"}, follow_redirects=False)
    assert denied.status_code == 401
    login = client.post(
        "/login",
        data={"api_key": "plr_test_key", "next": "/"},
        follow_redirects=False,
    )
    assert login.status_code == 303
    home = client.get("/")
    assert home.status_code == 200
    assert "Support router" in home.text
    assert "production" in home.text
    playground = client.get("/playground")
    assert playground.status_code == 200
    assert "Mode A" in playground.text
