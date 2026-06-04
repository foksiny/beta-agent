from __future__ import annotations

import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, AsyncGenerator, Literal, Optional


@dataclass
class StreamChunk:
    type: Literal["text", "thinking", "tool_start", "tool_delta", "tool_end",
                  "usage", "stop"]
    text: Optional[str] = None
    tool_id: Optional[str] = None
    tool_name: Optional[str] = None
    tool_input_delta: Optional[str] = None
    tool_input: Optional[dict] = None
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None


@dataclass
class Message:
    role: Literal["system", "user", "assistant", "tool"]
    content: Any = None
    tool_calls: Optional[list[dict]] = None
    tool_call_id: Optional[str] = None
    name: Optional[str] = None

    def to_dict(self) -> dict:
        d: dict = {"role": self.role}
        if self.content is not None:
            d["content"] = self.content
        if self.tool_calls:
            d["tool_calls"] = self.tool_calls
        if self.tool_call_id:
            d["tool_call_id"] = self.tool_call_id
        if self.name:
            d["name"] = self.name
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Message":
        return cls(
            role=d.get("role", "user"),
            content=d.get("content"),
            tool_calls=d.get("tool_calls"),
            tool_call_id=d.get("tool_call_id"),
            name=d.get("name"),
        )


@dataclass
class ToolCall:
    id: str
    name: str
    input: dict
    input_text: str = ""

    def to_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "input": self.input}


class StreamTimeoutError(Exception):
    def __init__(self, timeout: int):
        self.timeout = timeout
        super().__init__(f"Stream idle timeout after {timeout}s with no data")


class ProviderError(Exception):
    def __init__(self, message: str, status_code: Optional[int] = None):
        self.status_code = status_code
        super().__init__(message)


class BaseProvider(ABC):
    def __init__(self, api_key: str, model: str, base_url: Optional[str] = None):
        self.api_key = api_key
        self.model = model
        self.base_url = base_url or self._default_base_url()

    @abstractmethod
    def _default_base_url(self) -> str:
        ...

    @abstractmethod
    async def stream(
        self, messages: list[Message], tools: list[dict], max_tokens: int
    ) -> AsyncGenerator[StreamChunk, None]:
        ...

    @abstractmethod
    async def list_models(self) -> list[str]:
        ...

    def _handle_http_error(self, status: int, body: Any, provider_name: str,
                            headers: Optional[dict] = None) -> None:
        if status == 401:
            raise ProviderError(f"Invalid API key for {provider_name}", status)
        elif status == 429:
            retry_after = "unknown"
            if headers:
                retry_after = headers.get("Retry-After", headers.get("retry-after", "unknown"))
            if retry_after == "unknown":
                try:
                    data = json.loads(body) if isinstance(body, (str, bytes)) else {}
                except (json.JSONDecodeError, TypeError):
                    data = {}
                retry_after = data.get("retry_after", data.get("Retry-After", "unknown"))
            try:
                retry_seconds = int(float(retry_after))
                retry_after = f"{retry_seconds}"
            except (ValueError, TypeError):
                pass
            raise ProviderError(
                f"Rate limited. Retry after {retry_after}s.", status
            )
        elif status == 402:
            raise ProviderError(
                "Quota exceeded. Try lowering max_tokens in config.", status
            )
        elif 500 <= status < 600:
            raise ProviderError(
                f"Provider error ({status}). Retrying once…", status
            )
        elif status != 200:
            raise ProviderError(
                f"HTTP {status} from {provider_name}: {body}", status
            )
