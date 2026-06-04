from __future__ import annotations

import json
from typing import Any, AsyncGenerator

import httpx

from beta_agent.providers.base import (
    BaseProvider,
    Message,
    ProviderError,
    StreamChunk,
)


class GeminiProvider(BaseProvider):
    def _default_base_url(self) -> str:
        return "https://generativelanguage.googleapis.com/v1beta"

    def _convert_messages(self, messages: list[Message]) -> list[dict]:
        gemini_messages = []
        system_parts = []
        for m in messages:
            if m.role == "system":
                system_parts.append({"text": str(m.content or "")})
                continue
            role = "model" if m.role == "assistant" else "user"
            parts = []
            if m.content:
                if isinstance(m.content, str):
                    parts.append({"text": m.content})
                elif isinstance(m.content, list):
                    for part in m.content:
                        if isinstance(part, dict):
                            parts.append(part)
                        else:
                            parts.append({"text": str(part)})
            if m.tool_calls:
                for tc in m.tool_calls:
                    fn = tc.get("function", {})
                    try:
                        args = json.loads(fn.get("arguments", "{}"))
                    except json.JSONDecodeError:
                        args = {}
                    parts.append({
                        "functionCall": {
                            "name": fn.get("name", ""),
                            "args": args,
                        }
                    })
            if m.role == "tool":
                parts.append({
                    "functionResponse": {
                        "name": m.name or "unknown",
                        "response": {
                            "name": m.name or "unknown",
                            "content": str(m.content or ""),
                        },
                    }
                })
            if parts:
                gemini_messages.append({"role": role, "parts": parts})
        return gemini_messages, system_parts

    async def stream(
        self, messages: list[Message], tools: list[dict], max_tokens: int
    ) -> AsyncGenerator[StreamChunk, None]:
        converted, system_parts = self._convert_messages(messages)
        body: dict[str, Any] = {
            "contents": converted,
            "generationConfig": {
                "maxOutputTokens": max_tokens if max_tokens > 0 else 8192,
            },
        }
        if system_parts:
            body["systemInstruction"] = {"parts": system_parts}

        if tools:
            converted_tools = []
            for t in tools:
                fn = t.get("function", t)
                converted_tools.append({
                    "functionDeclarations": [{
                        "name": fn.get("name", ""),
                        "description": fn.get("description", ""),
                        "parameters": fn.get("parameters", {}),
                    }]
                })
            body["tools"] = converted_tools

        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": self.api_key,
        }
        url = f"{self.base_url}/models/{self.model}:streamGenerateContent"

        async with httpx.AsyncClient(timeout=httpx.Timeout(600.0)) as client:
            async with client.stream("POST", url, json=body, headers=headers) as resp:
                if resp.status_code != 200:
                    body_text = await resp.aread()
                    try:
                        err_data = json.loads(body_text)
                        err_msg = str(err_data.get("error", {}).get("message", body_text))
                    except (json.JSONDecodeError, AttributeError):
                        err_msg = str(body_text)
                    self._handle_http_error(resp.status_code, err_msg, "Gemini", dict(resp.headers))

                async for line in resp.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    data_str = line[6:].strip()
                    if not data_str:
                        continue
                    try:
                        event = json.loads(data_str)
                    except json.JSONDecodeError:
                        continue

                    candidates = event.get("candidates", [])
                    if not candidates:
                        continue

                    content = candidates[0].get("content", {})
                    parts = content.get("parts", [])

                    for part in parts:
                        if "text" in part:
                            yield StreamChunk(type="text", text=part["text"])
                        if "functionCall" in part:
                            fc = part["functionCall"]
                            yield StreamChunk(
                                type="tool_start",
                                tool_id=fc.get("name", "fc_1"),
                                tool_name=fc.get("name", ""),
                            )
                            yield StreamChunk(
                                type="tool_end",
                                tool_id=fc.get("name", "fc_1"),
                                tool_name=fc.get("name", ""),
                                tool_input=fc.get("args", {}),
                            )

        yield StreamChunk(type="stop")

    async def list_models(self) -> list[str]:
        url = f"{self.base_url}/models"
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.get(url, headers={
                "x-goog-api-key": self.api_key,
            })
            if resp.status_code != 200:
                return ["gemini-2.0-flash", "gemini-1.5-pro", "gemini-1.5-flash"]
            try:
                data = resp.json()
                models = []
                for m in data.get("models", []):
                    name = m.get("name", "").replace("models/", "")
                    if "gemini" in name:
                        models.append(name)
                return sorted(set(models))
            except (json.JSONDecodeError, KeyError):
                return ["gemini-2.0-flash", "gemini-1.5-pro", "gemini-1.5-flash"]
