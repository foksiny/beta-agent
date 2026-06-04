from __future__ import annotations

import json
import os
import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, Optional

from beta_agent.config.settings import SESSIONS_DIR


@dataclass
class TokenUsage:
    input_tokens: int = 0
    output_tokens: int = 0

    def add(self, input_t: int = 0, output_t: int = 0) -> None:
        self.input_tokens += input_t
        self.output_tokens += output_t


@dataclass
class TodoItem:
    description: str
    completed: bool = False


@dataclass
class TodoList:
    name: str
    items: list[TodoItem] = field(default_factory=list)


@dataclass
class PlanDocument:
    name: str
    content: str


@dataclass
class BitCheckpoint:
    checkpoint_id: int
    description: str
    created_at: str
    file_snapshots: dict[str, str]
    conversation_length: int


@dataclass
class GoalState:
    objective: str
    phase: str = "BRAINSTORM"
    plan_name: Optional[str] = None
    todo_list_name: Optional[str] = None


@dataclass
class SessionState:
    session_id: str
    name: str
    created_at: str
    messages: list[dict]
    todos: dict[str, TodoList]
    plans: dict[str, PlanDocument]
    loaded_skills: list[str]
    bit_checkpoints: list[BitCheckpoint]
    token_usage: TokenUsage
    goal_state: Optional[GoalState]
    max_tool_iterations: int
    mode: Literal["normal", "yolo"]
    model: str
    provider: str

    @classmethod
    def create(cls, name: str = "default", model: str = "claude-sonnet-4",
               provider: str = "anthropic", mode: Literal["normal", "yolo"] = "normal") -> "SessionState":
        return cls(
            session_id=str(uuid.uuid4())[:8],
            name=name,
            created_at=datetime.now(timezone.utc).isoformat(),
            messages=[],
            todos={},
            plans={},
            loaded_skills=[],
            bit_checkpoints=[],
            token_usage=TokenUsage(),
            goal_state=None,
            max_tool_iterations=50,
            mode=mode,
            model=model,
            provider=provider,
        )

    def add_tokens(self, input_t: int = 0, output_t: int = 0) -> None:
        self.token_usage.add(input_t, output_t)

    def to_dict(self) -> dict:
        return {
            "session_id": self.session_id,
            "name": self.name,
            "created_at": self.created_at,
            "messages": self.messages,
            "todos": {
                k: {"name": v.name, "items": [asdict(i) for i in v.items]}
                for k, v in self.todos.items()
            },
            "plans": {
                k: {"name": v.name, "content": v.content}
                for k, v in self.plans.items()
            },
            "loaded_skills": self.loaded_skills,
            "bit_checkpoints": [
                {
                    "checkpoint_id": bc.checkpoint_id,
                    "description": bc.description,
                    "created_at": bc.created_at,
                    "file_snapshots": bc.file_snapshots,
                    "conversation_length": bc.conversation_length,
                }
                for bc in self.bit_checkpoints
            ],
            "token_usage": asdict(self.token_usage),
            "goal_state": asdict(self.goal_state) if self.goal_state else None,
            "max_tool_iterations": self.max_tool_iterations,
            "mode": self.mode,
            "model": self.model,
            "provider": self.provider,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "SessionState":
        todos = {}
        for k, v in d.get("todos", {}).items():
            items = [TodoItem(**i) for i in v.get("items", [])]
            todos[k] = TodoList(name=v.get("name", k), items=items)

        plans = {}
        for k, v in d.get("plans", {}).items():
            plans[k] = PlanDocument(name=v.get("name", k), content=v.get("content", ""))

        bcs = [
            BitCheckpoint(
                checkpoint_id=bc["checkpoint_id"],
                description=bc["description"],
                created_at=bc["created_at"],
                file_snapshots=bc["file_snapshots"],
                conversation_length=bc["conversation_length"],
            )
            for bc in d.get("bit_checkpoints", [])
        ]

        gs = d.get("goal_state")
        goal_state = GoalState(**gs) if gs else None

        tu = TokenUsage(**d.get("token_usage", {}))

        return cls(
            session_id=d.get("session_id", ""),
            name=d.get("name", "default"),
            created_at=d.get("created_at", ""),
            messages=d.get("messages", []),
            todos=todos,
            plans=plans,
            loaded_skills=d.get("loaded_skills", []),
            bit_checkpoints=bcs,
            token_usage=tu,
            goal_state=goal_state,
            max_tool_iterations=d.get("max_tool_iterations", 50),
            mode=d.get("mode", "normal"),
            model=d.get("model", "claude-sonnet-4"),
            provider=d.get("provider", "anthropic"),
        )


def save_session(state: SessionState) -> None:
    SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
    path = SESSIONS_DIR / f"{state.session_id}.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(str(tmp), str(path))


def load_session(session_id: str) -> Optional[SessionState]:
    path = SESSIONS_DIR / f"{session_id}.json"
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return SessionState.from_dict(data)
    except (json.JSONDecodeError, OSError, KeyError):
        return None


def delete_session(session_id: str) -> bool:
    path = SESSIONS_DIR / f"{session_id}.json"
    if not path.exists():
        return False
    path.unlink()
    return True


def list_sessions() -> list[dict]:
    if not SESSIONS_DIR.exists():
        return []
    sessions = []
    for p in sorted(SESSIONS_DIR.glob("*.json")):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            sessions.append({
                "session_id": data.get("session_id", p.stem),
                "name": data.get("name", p.stem),
                "created_at": data.get("created_at", ""),
                "message_count": len(data.get("messages", [])),
            })
        except (json.JSONDecodeError, OSError):
            pass
    return sessions


MEMORY_PATH = SESSIONS_DIR / "cross_session_memory.json"


def load_cross_session_memory() -> dict[str, dict]:
    if not MEMORY_PATH.exists():
        return {}
    try:
        return json.loads(MEMORY_PATH.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def save_cross_session_memory(memory: dict[str, dict]) -> None:
    SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
    tmp = MEMORY_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(memory, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(str(tmp), str(MEMORY_PATH))


def update_session_summary(session_id: str, name: str, summary: str) -> None:
    memory = load_cross_session_memory()
    memory[session_id] = {
        "name": name,
        "summary": summary,
        "last_active": datetime.now(timezone.utc).isoformat(),
    }
    save_cross_session_memory(memory)


def get_session_summaries(exclude_id: Optional[str] = None) -> str:
    memory = load_cross_session_memory()
    if not memory:
        return ""
    lines = []
    sorted_ids = sorted(
        memory.keys(),
        key=lambda sid: memory[sid].get("last_active", ""),
        reverse=True,
    )
    for sid in sorted_ids[:5]:
        if exclude_id and sid == exclude_id:
            continue
        entry = memory[sid]
        summary = entry.get("summary", "")
        if len(summary) > 300:
            summary = summary[:300] + "\u2026"
        lines.append(f"- {entry.get('name', sid)}: {summary}")
    if not lines:
        return ""
    return "\n".join(lines)
