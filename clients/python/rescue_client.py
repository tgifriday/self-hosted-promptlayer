"""Lightweight PromptLayer Rescue helper.

Drop-in cutover helper for applications that previously called PromptLayer.
Provider keys stay in the application process. This client only talks to the
self-hosted Rescue API.
"""

from __future__ import annotations

import os
import time
from typing import Any, Optional

import httpx


class RescueClient:
    def __init__(
        self,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        timeout: float = 5.0,
    ) -> None:
        self.base_url = (base_url or os.environ["RESCUE_BASE_URL"]).rstrip("/")
        self.api_key = api_key or os.environ["RESCUE_API_KEY"]
        self.timeout = timeout

    def _headers(self) -> dict[str, str]:
        return {"X-API-KEY": self.api_key, "Content-Type": "application/json"}

    def get_template(
        self,
        prompt_name: str,
        *,
        label: Optional[str] = None,
        version: Optional[int] = None,
        input_variables: Optional[dict[str, Any]] = None,
        provider: Optional[str] = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {}
        if label:
            payload["label"] = label
        if version:
            payload["version"] = version
        if input_variables:
            payload["input_variables"] = input_variables
        if provider:
            payload["provider"] = provider
        response = httpx.post(
            f"{self.base_url}/prompt-templates/{prompt_name}",
            headers=self._headers(),
            json=payload,
            timeout=self.timeout,
        )
        response.raise_for_status()
        return response.json()

    def publish(
        self,
        prompt_name: str,
        prompt_template: dict[str, Any],
        *,
        commit_message: Optional[str] = None,
        metadata: Optional[dict[str, Any]] = None,
        release_labels: Optional[list[str]] = None,
        tags: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        response = httpx.post(
            f"{self.base_url}/rest/prompt-templates",
            headers=self._headers(),
            json={
                "prompt_template": {"prompt_name": prompt_name, "tags": tags or []},
                "prompt_version": {
                    "prompt_template": prompt_template,
                    "commit_message": commit_message,
                    "metadata": metadata,
                },
                "release_labels": release_labels,
            },
            timeout=self.timeout,
        )
        response.raise_for_status()
        return response.json()

    def log_request(self, payload: dict[str, Any], timeout: float = 3.0) -> dict[str, Any]:
        response = httpx.post(
            f"{self.base_url}/log-request",
            headers=self._headers(),
            json=payload,
            timeout=timeout,
        )
        response.raise_for_status()
        return response.json()

    def log_chat(
        self,
        *,
        provider: str,
        model: str,
        messages: list[dict[str, Any]],
        output_message: dict[str, Any],
        started_at: float,
        ended_at: Optional[float] = None,
        prompt_name: Optional[str] = None,
        prompt_version_number: Optional[int] = None,
        prompt_input_variables: Optional[dict[str, Any]] = None,
        input_tokens: Optional[int] = None,
        output_tokens: Optional[int] = None,
        tags: Optional[list[str]] = None,
        metadata: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        return self.log_request(
            {
                "provider": provider,
                "model": model,
                "input": {"type": "chat", "messages": messages},
                "output": {"type": "chat", "messages": [output_message]},
                "request_start_time": started_at,
                "request_end_time": ended_at or time.time(),
                "prompt_name": prompt_name,
                "prompt_version_number": prompt_version_number,
                "prompt_input_variables": prompt_input_variables or {},
                "input_tokens": input_tokens or 0,
                "output_tokens": output_tokens or 0,
                "tags": tags or [],
                "metadata": metadata or {},
            }
        )
