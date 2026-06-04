from __future__ import annotations

import json
from typing import Any, AsyncGenerator

import httpx

from beta_agent.providers.base import (
    BaseProvider,
    Message,
    StreamChunk,
)


class OpenRouterProvider(BaseProvider):
    def _default_base_url(self) -> str:
        return "https://openrouter.ai/api/v1"

    def _build_headers(self) -> dict:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://github.com/beta-agent",
            "X-Title": "beta-agent",
        }

    async def stream(
        self, messages: list[Message], tools: list[dict], max_tokens: int
    ) -> AsyncGenerator[StreamChunk, None]:
        body: dict[str, Any] = {
            "model": self.model,
            "stream": True,
            "messages": [m.to_dict() for m in messages],
        }
        actual_max = max_tokens if max_tokens > 0 else 8192
        body["max_tokens"] = actual_max
        if tools:
            body["tools"] = tools

        headers = self._build_headers()
        url = f"{self.base_url}/chat/completions"

        async with httpx.AsyncClient(timeout=httpx.Timeout(600.0)) as client:
            async with client.stream("POST", url, json=body, headers=headers) as resp:
                if resp.status_code != 200:
                    body_text = await resp.aread()
                    try:
                        err_data = json.loads(body_text)
                        err_msg = str(err_data.get("error", {}).get("message", body_text))
                    except (json.JSONDecodeError, AttributeError):
                        err_msg = str(body_text)
                    self._handle_http_error(resp.status_code, err_msg, "OpenRouter", dict(resp.headers))

                tool_acc: dict[int, dict[str, str]] = {}

                async for line in resp.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    data_str = line[6:].strip()
                    if not data_str or data_str == "[DONE]":
                        continue
                    try:
                        event = json.loads(data_str)
                    except json.JSONDecodeError:
                        continue

                    choices = event.get("choices", [])
                    if not choices:
                        usage = event.get("usage")
                        if usage:
                            yield StreamChunk(
                                type="usage",
                                input_tokens=usage.get("prompt_tokens"),
                                output_tokens=usage.get("completion_tokens"),
                            )
                        continue

                    delta = choices[0].get("delta", {})
                    finish = choices[0].get("finish_reason")

                    if delta.get("content"):
                        yield StreamChunk(type="text", text=delta["content"])

                    if delta.get("tool_calls"):
                        for tc_chunk in delta["tool_calls"]:
                            idx = tc_chunk.get("index", 0)
                            fn = tc_chunk.get("function", {})
                            if idx not in tool_acc:
                                tool_acc[idx] = {"id": "", "name": "", "arguments": ""}

                            tid = tc_chunk.get("id", "")
                            if tid:
                                tool_acc[idx]["id"] = tid
                            name = fn.get("name", "")
                            if name:
                                tool_acc[idx]["name"] = name
                                yield StreamChunk(
                                    type="tool_start",
                                    tool_id=tid or f"call_{idx}",
                                    tool_name=name,
                                )
                            args = fn.get("arguments", "")
                            if args:
                                tool_acc[idx]["arguments"] += args
                                yield StreamChunk(
                                    type="tool_delta",
                                    tool_id=tool_acc[idx]["id"] or f"call_{idx}",
                                    tool_input_delta=args,
                                )

                    if finish:
                        for idx, acc in tool_acc.items():
                            try:
                                parsed = json.loads(acc.get("arguments", "{}"))
                            except json.JSONDecodeError:
                                parsed = {}
                            yield StreamChunk(
                                type="tool_end",
                                tool_id=acc.get("id", f"call_{idx}"),
                                tool_name=acc.get("name", ""),
                                tool_input=parsed,
                            )
                        tool_acc.clear()
                        yield StreamChunk(type="stop")

                if tool_acc:
                    for idx, acc in tool_acc.items():
                        try:
                            parsed = json.loads(acc.get("arguments", "{}"))
                        except json.JSONDecodeError:
                            parsed = {}
                        yield StreamChunk(
                            type="tool_end",
                            tool_id=acc.get("id", f"call_{idx}"),
                            tool_name=acc.get("name", ""),
                            tool_input=parsed,
                        )
                yield StreamChunk(type="stop")

    async def list_models(self) -> list[str]:
        url = f"{self.base_url}/models"
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.get(url, headers=self._build_headers())
            if resp.status_code != 200:
                return ["claude-sonnet-4", "gpt-4o", "gpt-4o-mini"]
            try:
                data = resp.json()
                models = []
                for m in data.get("data", []):
                    ctx = m.get("context_length", 0) or 0
                    if ctx > 4096:
                        models.append(m.get("id", ""))
                return sorted(set(models))
            except (json.JSONDecodeError, KeyError):
                return ["claude-sonnet-4", "gpt-4o", "gpt-4o-mini"]
