"""OpenAI-compatible VLM client for OpenAI, Gemini-compatible endpoints, OpenRouter and vLLM."""

from __future__ import annotations

import base64
from typing import Any

from openai import OpenAI

from fraudguard.config import missing_vlm_fields
from fraudguard.vlm.base import (
    VLMClient,
    VLMError,
    is_transient_provider_error,
    provider_status_code,
)


class OpenAICompatibleVLMClient(VLMClient):
    """Send one image + prompts to a chat-completions endpoint expecting JSON text."""

    is_mock = False

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        timeout: float = 60.0,
        max_retries: int = 1,
        max_tokens: int = 2048,
        client: Any | None = None,
    ) -> None:
        missing = missing_vlm_fields(base_url=base_url, api_key=api_key, model=model)
        if missing:
            raise ValueError("VLM configuration incomplete; missing: " + ", ".join(missing))
        self.model = model
        self.max_tokens = max_tokens
        if client is None:
            client = OpenAI(
                base_url=base_url,
                api_key=api_key,
                timeout=timeout,
                max_retries=max_retries,
            )
        self._client = client

    def complete(
        self,
        *,
        image_bytes: bytes,
        mime_type: str,
        system_prompt: str,
        user_prompt: str,
    ) -> str:
        encoded = base64.b64encode(image_bytes).decode("ascii")
        messages = [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": user_prompt},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{mime_type};base64,{encoded}"},
                    },
                ],
            },
        ]
        try:
            response = self._client.chat.completions.create(
                model=self.model,
                messages=messages,
                response_format={"type": "json_object"},
                temperature=0,
                max_tokens=self.max_tokens,
            )
            content = response.choices[0].message.content
        except Exception as exc:
            raise VLMError(
                f"VLM request failed: {exc}",
                transient=is_transient_provider_error(exc),
                status_code=provider_status_code(exc),
            ) from exc
        if content is None:
            raise VLMError("VLM returned empty content")
        return content
