"""Model access through any OpenAI-compatible endpoint (default: local cli-proxy-api)."""
from __future__ import annotations

from openai import BadRequestError, OpenAI

from .config import Settings


class LLM:
    def __init__(self, settings: Settings):
        self.model = settings.model
        self.client = OpenAI(base_url=settings.base_url, api_key=settings.api_key or "not-set",
                             timeout=120, max_retries=2)
        self._usage_in_stream = True

    def chat(self, messages: list[dict], tools: list[dict]):
        return self.client.chat.completions.create(
            model=self.model, messages=messages, tools=tools, tool_choice="auto", max_tokens=2048)

    def stream(self, messages: list[dict], tools: list[dict]):
        """Yield chat-completion chunks; tool-call arguments arrive in pieces."""
        kwargs = dict(model=self.model, messages=messages, tools=tools, tool_choice="auto",
                      max_tokens=2048, stream=True)
        if self._usage_in_stream:
            try:
                return self.client.chat.completions.create(**kwargs, stream_options={"include_usage": True})
            except BadRequestError:
                self._usage_in_stream = False  # endpoint does not support usage in streams
        return self.client.chat.completions.create(**kwargs)
