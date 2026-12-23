from __future__ import annotations

import re
from copy import deepcopy
from typing import Any, Optional

from jinja2 import StrictUndefined, TemplateError
from jinja2.sandbox import SandboxedEnvironment

FSTRING_VAR = re.compile(r"(?<!\{)\{([A-Za-z_][A-Za-z0-9_]*)\}(?!\})")
JINJA_VAR = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")
SNIPPET_RE = re.compile(
    r"@@@([A-Za-z0-9_./-]+)(?:@(version_number|label):([^@]+))?@@@"
)

_JINJA = SandboxedEnvironment(undefined=StrictUndefined, autoescape=False)


class RenderError(ValueError):
    pass


def detect_template_format(template: dict[str, Any]) -> str:
    declared = (template or {}).get("template_format")
    if declared in {"f-string", "jinja2"}:
        return declared
    blob = _template_text_blob(template)
    if "{{" in blob:
        return "jinja2"
    return "f-string"


def extract_variables(template: dict[str, Any]) -> list[str]:
    declared = template.get("input_variables") if isinstance(template, dict) else None
    found: list[str] = []
    if isinstance(declared, list):
        found.extend(str(v) for v in declared if v)
    blob = _template_text_blob(template)
    fmt = detect_template_format(template)
    pattern = JINJA_VAR if fmt == "jinja2" else FSTRING_VAR
    for match in pattern.findall(blob):
        if match not in found:
            found.append(match)
    return found


def render_text(text: str, variables: dict[str, Any], template_format: str) -> str:
    if text is None:
        return ""
    values = {str(k): "" if v is None else str(v) for k, v in (variables or {}).items()}
    if template_format == "jinja2":
        try:
            return _JINJA.from_string(text).render(**values)
        except TemplateError as exc:
            raise RenderError(str(exc)) from exc
    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        if name in values:
            return values[name]
        return match.group(0)

    return FSTRING_VAR.sub(replace, text)


def render_template(
    template: dict[str, Any],
    variables: Optional[dict[str, Any]] = None,
    template_format: Optional[str] = None,
) -> dict[str, Any]:
    rendered = deepcopy(template or {})
    fmt = template_format or detect_template_format(rendered)
    vars_ = variables or {}
    kind = rendered.get("type") or ("chat" if "messages" in rendered else "completion")
    rendered["type"] = kind
    if kind == "chat":
        messages = []
        for message in rendered.get("messages") or []:
            item = deepcopy(message)
            item["content"] = _render_content(item.get("content"), vars_, fmt)
            messages.append(item)
        rendered["messages"] = messages
    else:
        rendered["content"] = _render_content(rendered.get("content"), vars_, fmt)
    return rendered


def find_snippet_refs(template: dict[str, Any]) -> list[dict[str, Optional[str]]]:
    refs: list[dict[str, Optional[str]]] = []
    seen: set[tuple[str, Optional[str], Optional[str]]] = set()
    for match in SNIPPET_RE.finditer(_template_text_blob(template)):
        name, kind, value = match.group(1), match.group(2), match.group(3)
        key = (name, kind, value)
        if key in seen:
            continue
        seen.add(key)
        refs.append({"name": name, "kind": kind, "value": value, "raw": match.group(0)})
    return refs


def replace_snippets(template: dict[str, Any], replacements: dict[str, str]) -> dict[str, Any]:
    rendered = deepcopy(template or {})
    kind = rendered.get("type") or ("chat" if "messages" in rendered else "completion")
    if kind == "chat":
        messages = []
        for message in rendered.get("messages") or []:
            item = deepcopy(message)
            item["content"] = _map_content(item.get("content"), replacements)
            messages.append(item)
        rendered["messages"] = messages
    else:
        rendered["content"] = _map_content(rendered.get("content"), replacements)
    return rendered


def template_plain_text(template: dict[str, Any]) -> str:
    return _template_text_blob(template)


def to_openai_messages(template: dict[str, Any]) -> list[dict[str, str]]:
    kind = template.get("type") or ("chat" if "messages" in template else "completion")
    if kind == "chat":
        messages = []
        for message in template.get("messages") or []:
            messages.append(
                {
                    "role": message.get("role") or "user",
                    "content": _content_as_text(message.get("content")),
                }
            )
        return messages
    return [{"role": "user", "content": _content_as_text(template.get("content"))}]


def _render_content(content: Any, variables: dict[str, Any], fmt: str) -> Any:
    if content is None:
        return content
    if isinstance(content, str):
        return render_text(content, variables, fmt)
    if isinstance(content, list):
        out = []
        for block in content:
            if isinstance(block, dict) and "text" in block:
                item = deepcopy(block)
                item["text"] = render_text(str(block.get("text") or ""), variables, fmt)
                out.append(item)
            elif isinstance(block, str):
                out.append(render_text(block, variables, fmt))
            else:
                out.append(block)
        return out
    return content


def _map_content(content: Any, replacements: dict[str, str]) -> Any:
    if isinstance(content, str):
        return _replace_tokens(content, replacements)
    if isinstance(content, list):
        out = []
        for block in content:
            if isinstance(block, dict) and "text" in block:
                item = deepcopy(block)
                item["text"] = _replace_tokens(str(block.get("text") or ""), replacements)
                out.append(item)
            elif isinstance(block, str):
                out.append(_replace_tokens(block, replacements))
            else:
                out.append(block)
        return out
    return content


def _replace_tokens(text: str, replacements: dict[str, str]) -> str:
    def repl(match: re.Match[str]) -> str:
        raw = match.group(0)
        return replacements.get(raw, raw)

    return SNIPPET_RE.sub(repl, text)


def _content_as_text(content: Any) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict):
                if block.get("type") == "text" or "text" in block:
                    parts.append(str(block.get("text") or ""))
            elif isinstance(block, str):
                parts.append(block)
        return "".join(parts)
    return str(content)


def _template_text_blob(template: dict[str, Any]) -> str:
    if not isinstance(template, dict):
        return str(template or "")
    chunks: list[str] = []
    if "messages" in template:
        for message in template.get("messages") or []:
            chunks.append(_content_as_text(message.get("content")))
    if "content" in template:
        chunks.append(_content_as_text(template.get("content")))
    return "\n".join(chunks)
