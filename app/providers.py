from __future__ import annotations

from typing import Any, Optional

import httpx

from app.config import get_settings


class ProviderError(RuntimeError):
    pass


def available_providers() -> list[str]:
    settings = get_settings()
    names = []
    if settings.openai_api_key.strip():
        names.append("openai")
    if settings.anthropic_api_key.strip():
        names.append("anthropic")
    if settings.gemini_api_key.strip():
        names.append("gemini")
    return names


def run_chat(
    provider: str,
    model: str,
    messages: list[dict[str, str]],
    parameters: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    settings = get_settings()
    key = settings.provider_key(provider)
    if not key:
        raise ProviderError(
            "Mode A is active: no local provider keys are configured. "
            "Call the model from your application, or set a spend-capped key for Mode B."
        )
    parameters = parameters or {}
    provider = provider.lower()
    if provider == "openai":
        return _openai(key, model or settings.default_openai_model, messages, parameters)
    if provider == "anthropic":
        return _anthropic(key, model or settings.default_anthropic_model, messages, parameters)
    if provider in {"gemini", "google"}:
        return _gemini(key, model or settings.default_gemini_model, messages, parameters)
    raise ProviderError(f"Unsupported provider '{provider}'")


def _openai(key: str, model: str, messages: list[dict[str, str]], parameters: dict[str, Any]) -> dict[str, Any]:
    payload = {"model": model, "messages": messages, **{k: v for k, v in parameters.items() if k != "model"}}
    with httpx.Client(timeout=60.0) as client:
        response = client.post(
            "https://api.openai.com/v1/chat/completions",
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json=payload,
        )
    if response.status_code >= 400:
        raise ProviderError(f"OpenAI error {response.status_code}: {response.text[:500]}")
    data = response.json()
    choice = (data.get("choices") or [{}])[0]
    message = choice.get("message") or {}
    usage = data.get("usage") or {}
    return {
        "text": message.get("content") or "",
        "raw": data,
        "input_tokens": usage.get("prompt_tokens"),
        "output_tokens": usage.get("completion_tokens"),
        "model": data.get("model") or model,
        "provider": "openai",
    }


def _anthropic(key: str, model: str, messages: list[dict[str, str]], parameters: dict[str, Any]) -> dict[str, Any]:
    system = "\n".join(m["content"] for m in messages if m.get("role") == "system")
    chat = [{"role": m["role"] if m.get("role") in {"user", "assistant"} else "user", "content": m.get("content") or ""} for m in messages if m.get("role") != "system"]
    payload: dict[str, Any] = {
        "model": model,
        "max_tokens": parameters.get("max_tokens", 1024),
        "messages": chat or [{"role": "user", "content": ""}],
    }
    if system:
        payload["system"] = system
    if "temperature" in parameters:
        payload["temperature"] = parameters["temperature"]
    with httpx.Client(timeout=60.0) as client:
        response = client.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": key,
                "anthropic-version": "2023-06-01",
                "Content-Type": "application/json",
            },
            json=payload,
        )
    if response.status_code >= 400:
        raise ProviderError(f"Anthropic error {response.status_code}: {response.text[:500]}")
    data = response.json()
    texts = [block.get("text") or "" for block in data.get("content") or [] if isinstance(block, dict)]
    usage = data.get("usage") or {}
    return {
        "text": "".join(texts),
        "raw": data,
        "input_tokens": usage.get("input_tokens"),
        "output_tokens": usage.get("output_tokens"),
        "model": data.get("model") or model,
        "provider": "anthropic",
    }


def _gemini(key: str, model: str, messages: list[dict[str, str]], parameters: dict[str, Any]) -> dict[str, Any]:
    contents = []
    system = []
    for message in messages:
        if message.get("role") == "system":
            system.append(message.get("content") or "")
            continue
        role = "user" if message.get("role") != "assistant" else "model"
        contents.append({"role": role, "parts": [{"text": message.get("content") or ""}]})
    payload: dict[str, Any] = {"contents": contents or [{"role": "user", "parts": [{"text": ""}]}]}
    if system:
        payload["systemInstruction"] = {"parts": [{"text": "\n".join(system)}]}
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    with httpx.Client(timeout=60.0) as client:
        response = client.post(url, params={"key": key}, json=payload)
    if response.status_code >= 400:
        raise ProviderError(f"Gemini error {response.status_code}: {response.text[:500]}")
    data = response.json()
    candidates = data.get("candidates") or [{}]
    parts = (((candidates[0] or {}).get("content") or {}).get("parts") or [])
    text = "".join(part.get("text") or "" for part in parts if isinstance(part, dict))
    usage = data.get("usageMetadata") or {}
    return {
        "text": text,
        "raw": data,
        "input_tokens": usage.get("promptTokenCount"),
        "output_tokens": usage.get("candidatesTokenCount"),
        "model": model,
        "provider": "gemini",
    }
