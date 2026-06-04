from __future__ import annotations

import json
from typing import Any, AsyncGenerator, Optional

import httpx

from beta_agent.providers.base import (
    BaseProvider,
    Message,
    ProviderError,
    StreamChunk,
    StreamTimeoutError,
)


class AnthropicProvider(BaseProvider):
    def _default_base_url(self) -> str:
        return "https://api.anthropic.com"

    def _build_headers(self) -> dict:
        return {
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }

    def _convert_messages(self, messages: list[Message]) -> list[dict]:
        result = []
        system = None
        for m in messages:
            if m.role == "system":
                system = m.content
                continue
            d = {"role": m.role}
            if m.role == "tool":
                d["content"] = [
                    {
                        "type": "tool_result",
                        "tool_use_id": m.tool_call_id or "",
                        "content": str(m.content or ""),
                    }
                ]
            elif m.tool_calls:
                content = []
                if m.content:
                    content.append({"type": "text", "text": str(m.content)})
                for tc in m.tool_calls:
                    content.append({
                        "type": "tool_use",
                        "id": tc.get("id", ""),
                        "name": tc.get("function", {}).get("name", ""),
                        "input": json.loads(tc.get("function", {}).get("arguments", "{}")),
                    })
                d["content"] = content
            else:
                if isinstance(m.content, list):
                    d["content"] = m.content
                else:
                    d["content"] = [{"type": "text", "text": str(m.content or "")}]
            result.append(d)
        return result, system

    def _convert_tools(self, tools: list[dict]) -> list[dict]:
        converted = []
        for t in tools:
            fn = t.get("function", t)
            converted.append({
                "name": fn.get("name", ""),
                "description": fn.get("description", ""),
                "input_schema": fn.get("parameters", {}),
            })
        return converted

    async def stream(
        self, messages: list[Message], tools: list[dict], max_tokens: int
    ) -> AsyncGenerator[StreamChunk, None]:
        converted_messages, system = self._convert_messages(messages)
        converted_tools = self._convert_tools(tools)
        actual_max_tokens = max_tokens if max_tokens > 0 else 8192

        body: dict[str, Any] = {
            "model": self.model,
            "max_tokens": actual_max_tokens,
            "stream": True,
            "messages": converted_messages,
        }
        if system:
            body["system"] = system
        if converted_tools:
            body["tools"] = converted_tools

        headers = self._build_headers()
        url = f"{self.base_url}/v1/messages"

        async with httpx.AsyncClient(timeout=httpx.Timeout(600.0)) as client:
            async with client.stream("POST", url, json=body, headers=headers) as resp:
                if resp.status_code != 200:
                    body_text = await resp.aread()
                    try:
                        err_data = json.loads(body_text)
                        err_msg = err_data.get("error", {}).get("message", str(body_text))
                    except (json.JSONDecodeError, AttributeError):
                        err_msg = str(body_text)
                    self._handle_http_error(resp.status_code, err_msg, "Anthropic", dict(resp.headers))

                content_blocks: dict[int, dict] = {}
                current_text = ""
                item = None

                async for line in resp.aiter_lines():
                    if item is not None:
                        import asyncio
                        if hasattr(self, '_last_chunk_time'):
                            self._last_chunk_time = None

                    if not line.startswith("data: "):
                        continue
                    data_str = line[6:].strip()
                    if not data_str or data_str == "[DONE]":
                        continue

                    try:
                        event_data = json.loads(data_str)
                    except json.JSONDecodeError:
                        continue

                    evt_type = event_data.get("type", "")

                    if evt_type == "message_start":
                        msg = event_data.get("message", {})
                        usage = msg.get("usage", {})
                        if usage:
                            yield StreamChunk(
                                type="usage",
                                input_tokens=usage.get("input_tokens"),
                                output_tokens=usage.get("output_tokens", 0),
                            )

                    elif evt_type == "content_block_start":
                        block = event_data.get("content_block", {})
                        idx = event_data.get("index", 0)
                        btype = block.get("type", "")
                        if btype == "text":
                            content_blocks[idx] = {"type": "text", "text": ""}
                        elif btype == "tool_use":
                            content_blocks[idx] = {
                                "type": "tool_use",
                                "id": block.get("id", ""),
                                "name": block.get("name", ""),
                                "input": "",
                            }
                            yield StreamChunk(
                                type="tool_start",
                                tool_id=block.get("id", ""),
                                tool_name=block.get("name", ""),
                            )
                        elif btype == "thinking":
                            content_blocks[idx] = {"type": "thinking", "text": ""}

                    elif evt_type == "content_block_delta":
                        delta = event_data.get("delta", {})
                        idx = event_data.get("index", 0)
                        dtype = delta.get("type", "")
                        block = content_blocks.get(idx, {})
                        if dtype == "text_delta":
                            text = delta.get("text", "")
                            block["text"] = block.get("text", "") + text
                            content_blocks[idx] = block
                            yield StreamChunk(type="text", text=text)
                        elif dtype == "input_json_delta":
                            partial = delta.get("partial_json", "")
                            block["input"] = block.get("input", "") + partial
                            content_blocks[idx] = block
                            yield StreamChunk(
                                type="tool_delta",
                                tool_id=block.get("id"),
                                tool_input_delta=partial,
                            )
                        elif dtype == "thinking_delta":
                            text = delta.get("thinking", "")
                            block["text"] = block.get("text", "") + text
                            content_blocks[idx] = block
                            yield StreamChunk(type="thinking", text=text)
                        elif dtype == "signature_delta":
                            pass

                    elif evt_type == "content_block_stop":
                        idx = event_data.get("index", 0)
                        block = content_blocks.get(idx, {})
                        if block.get("type") == "tool_use":
                            try:
                                tool_input = json.loads(block.get("input", "{}"))
                            except json.JSONDecodeError:
                                tool_input = {}
                            yield StreamChunk(
                                type="tool_end",
                                tool_id=block.get("id"),
                                tool_name=block.get("name"),
                                tool_input=tool_input,
                            )

                    elif evt_type == "message_delta":
                        delta = event_data.get("delta", {})
                        usage = event_data.get("usage", {})
                        if usage:
                            yield StreamChunk(
                                type="usage",
                                output_tokens=usage.get("output_tokens"),
                            )
                        stop_reason = delta.get("stop_reason")
                        if stop_reason:
                            yield StreamChunk(type="stop")

                    elif evt_type == "message_stop":
                        yield StreamChunk(type="stop")
                        return

                yield StreamChunk(type="stop")

    async def list_models(self) -> list[str]:
        return [
            "claude-sonnet-4",
            "claude-opus-4",
            "claude-3-5-sonnet-20241022",
            "claude-3-5-haiku-20241022",
        ]
