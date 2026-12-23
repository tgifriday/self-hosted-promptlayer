from app.rendering import render_template


def test_fstring_rendering_does_not_mangle_json_or_jinja_markers():
    template = {
        "type": "completion",
        "template_format": "f-string",
        "content": [
            {
                "type": "text",
                "text": 'Hello {name}. Keep {"ok": true} and {{name}} untouched.',
            }
        ],
    }
    rendered = render_template(template, {"name": "Ada"})
    text = rendered["content"][0]["text"]
    assert text == 'Hello Ada. Keep {"ok": true} and {{name}} untouched.'


def test_jinja_rendering_leaves_fstring_markers_alone():
    template = {
        "type": "chat",
        "template_format": "jinja2",
        "messages": [
            {
                "role": "user",
                "content": [{"type": "text", "text": "Hello {{ name }}. Keep {name} untouched."}],
            }
        ],
    }
    rendered = render_template(template, {"name": "Ada"})
    text = rendered["messages"][0]["content"][0]["text"]
    assert text == "Hello Ada. Keep {name} untouched."


def test_api_renders_both_formats(client, api_headers):
    client.post(
        "/rest/prompt-templates",
        headers=api_headers,
        json={
            "prompt_template": {"prompt_name": "fstring-demo"},
            "prompt_version": {
                "prompt_template": {
                    "type": "completion",
                    "template_format": "f-string",
                    "content": [{"type": "text", "text": "Hi {name} :: {\"a\": 1}"}],
                    "input_variables": ["name"],
                }
            },
        },
    )
    client.post(
        "/rest/prompt-templates",
        headers=api_headers,
        json={
            "prompt_template": {"prompt_name": "jinja-demo"},
            "prompt_version": {
                "prompt_template": {
                    "type": "completion",
                    "template_format": "jinja2",
                    "content": [{"type": "text", "text": "Hi {{ name }} :: {\"a\": 1}"}],
                    "input_variables": ["name"],
                }
            },
        },
    )
    fstring = client.post(
        "/prompt-templates/fstring-demo",
        headers=api_headers,
        json={"input_variables": {"name": "Ada"}},
    ).json()
    jinja = client.post(
        "/prompt-templates/jinja-demo",
        headers=api_headers,
        json={"input_variables": {"name": "Ada"}},
    ).json()
    assert fstring["prompt_template"]["content"][0]["text"] == 'Hi Ada :: {"a": 1}'
    assert jinja["prompt_template"]["content"][0]["text"] == 'Hi Ada :: {"a": 1}'
