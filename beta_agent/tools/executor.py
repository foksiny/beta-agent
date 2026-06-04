from __future__ import annotations

import asyncio
import difflib
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Optional

from beta_agent.core.sessions import (
    BitCheckpoint,
    GoalState,
    PlanDocument,
    SessionState,
    TodoItem,
    TodoList,
)
from beta_agent.providers.base import Message, ToolCall
from beta_agent.config.settings import SKILLS_DIR, get_skill_names


def safe_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(content, encoding="utf-8")
    os.replace(str(tmp), str(path))


def _check_path(work_dir: Path, target: str) -> Path:
    resolved = (work_dir / target).resolve()
    if not str(resolved).startswith(str(work_dir.resolve())):
        raise PermissionError(
            f"Path '{target}' is outside the working directory. Aborting."
        )
    return resolved


def _is_binary(path: Path) -> bool:
    try:
        with path.open("rb") as f:
            head = f.read(512)
            return b"\x00" in head
    except OSError:
        return True


def _is_gitignored(path: Path, work_dir: Path) -> bool:
    gitignore = work_dir / ".gitignore"
    if not gitignore.exists():
        return False
    try:
        rel = str(path.relative_to(work_dir)).replace("\\", "/")
        patterns = gitignore.read_text(encoding="utf-8").splitlines()
        for line in patterns:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if any(c in line for c in "*?["):
                import fnmatch
                if fnmatch.fnmatch(rel, line):
                    return True
            elif line.startswith("/"):
                if rel == line[1:] or rel.startswith(line[1:] + "/"):
                    return True
            else:
                if rel == line or rel.startswith(line + "/"):
                    return True
    except (ValueError, OSError):
        return False
    return False


class TerminalSession:
    def __init__(self, terminal_id: int):
        self.terminal_id = terminal_id
        self.process: Optional[asyncio.subprocess.Process] = None
        self._buffer = bytearray()
        self._lock = asyncio.Lock()

    async def start(self) -> None:
        self.process = await asyncio.create_subprocess_shell(
            "cmd.exe",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        asyncio.create_task(self._reader())

    async def _reader(self) -> None:
        if not self.process or not self.process.stdout:
            return
        while True:
            chunk = await self.process.stdout.read(4096)
            if not chunk:
                break
            async with self._lock:
                self._buffer.extend(chunk)
                if len(self._buffer) > 4096:
                    self._buffer = self._buffer[-4096:]

    async def send(self, command: str) -> None:
        if not self.process or not self.process.stdin:
            raise RuntimeError("Terminal not running")
        self.process.stdin.write((command + "\n").encode("utf-8"))
        await self.process.stdin.drain()

    async def read_output(self) -> str:
        async with self._lock:
            return self._buffer.decode("utf-8", errors="replace")

    async def stop(self) -> None:
        if self.process:
            try:
                self.process.terminate()
                await asyncio.wait_for(self.process.wait(), timeout=3.0)
            except asyncio.TimeoutError:
                try:
                    self.process.kill()
                    await self.process.wait()
                except ProcessLookupError:
                    pass


class Executor:
    def __init__(self, work_dir: Path, session: SessionState,
                 renderer: Any, confirm_callback: Any = None):
        self.work_dir = work_dir
        self.session = session
        self.renderer = renderer
        self.confirm_callback = confirm_callback
        self._terminals: dict[int, TerminalSession] = {}
        self._subagent_semaphore = asyncio.Semaphore(5)

    async def execute(self, tool_call: ToolCall) -> str:
        handlers = {
            "read_file": self._read_file,
            "write_file": self._write_file,
            "edit_file": self._edit_file,
            "delete_file": self._delete_file,
            "delete_dir": self._delete_dir,
            "glob_files": self._glob_files,
            "grep_files": self._grep_files,
            "terminal_send": self._terminal_send,
            "terminal_read": self._terminal_read,
            "terminal_stop": self._terminal_stop,
            "todo_create": self._todo_create,
            "todo_check": self._todo_check,
            "plan_create": self._plan_create,
            "bit_checkpoint": self._bit_checkpoint,
            "bit_diff": self._bit_diff,
            "bit_restore": self._bit_restore,
            "bit_undo_file": self._bit_undo_file,
            "spawn_subagent": self._spawn_subagent,
            "skill_load": self._skill_load,
            "skill_unload": self._skill_unload,
        }
        handler = handlers.get(tool_call.name)
        if not handler:
            return f"Unknown tool: {tool_call.name}"
        try:
            result = await handler(tool_call.input)
            return str(result)
        except PermissionError as e:
            return f"ERROR: {e}"
        except FileNotFoundError as e:
            return f"ERROR: File not found: {e}"
        except Exception as e:
            return f"ERROR: {type(e).__name__}: {e}"

    async def _confirm_destructive(self, action: str) -> bool:
        if self.confirm_callback:
            return await self.confirm_callback(action)
        return True

    def _needs_confirmation(self, tool_name: str) -> bool:
        from beta_agent.tools.definitions import DESTRUCTIVE_TOOLS
        return tool_name in DESTRUCTIVE_TOOLS and self.session.mode == "normal"

    async def _read_file(self, args: dict) -> str:
        path = _check_path(self.work_dir, args.get("path", ""))
        if not path.exists():
            raise FileNotFoundError(path)
        if path.is_dir():
            return "\n".join(str(p.name) for p in path.iterdir())
        offset = args.get("offset", 1) or 1
        limit = args.get("limit", 2000) or 2000
        lines = path.read_text(encoding="utf-8").splitlines()
        start = max(0, offset - 1)
        selected = lines[start:start + limit]
        result = "\n".join(
            f"{i + 1}: {l}" for i, l in enumerate(selected, start=start + 1)
        )
        return result or "(empty file)"

    async def _write_file(self, args: dict) -> str:
        if self._needs_confirmation("write_file"):
            ok = await self._confirm_destructive(f"write_file {args.get('path', '')}")
            if not ok:
                return "ACTION_CANCELLED_BY_USER"
        path = _check_path(self.work_dir, args.get("path", ""))
        content = args.get("content", "")
        safe_write(path, content)
        size = len(content.encode("utf-8"))
        self.renderer._file_writes += 1
        return f"Written {size} bytes to {path}"

    async def _edit_file(self, args: dict) -> str:
        path = _check_path(self.work_dir, args.get("path", ""))
        if not path.exists():
            raise FileNotFoundError(path)
        old = args.get("old_string", "")
        new = args.get("new_string", "")
        content = path.read_text(encoding="utf-8")
        if old not in content:
            return "ERROR: old_string not found in file"
        if content.count(old) > 1:
            return "ERROR: Found multiple matches for old_string. Provide more surrounding context."
        content = content.replace(old, new, 1)
        safe_write(path, content)
        return f"Edited {path}"

    async def _delete_file(self, args: dict) -> str:
        if self._needs_confirmation("delete_file"):
            ok = await self._confirm_destructive(f"delete_file {args.get('path', '')}")
            if not ok:
                return "ACTION_CANCELLED_BY_USER"
        path = _check_path(self.work_dir, args.get("path", ""))
        if not path.exists():
            raise FileNotFoundError(path)
        if path.is_dir():
            return "ERROR: Is a directory. Use delete_dir instead."
        path.unlink()
        return f"Deleted {path}"

    async def _delete_dir(self, args: dict) -> str:
        if self._needs_confirmation("delete_dir"):
            ok = await self._confirm_destructive(f"delete_dir {args.get('path', '')}")
            if not ok:
                return "ACTION_CANCELLED_BY_USER"
        path = _check_path(self.work_dir, args.get("path", ""))
        if not path.exists():
            raise FileNotFoundError(path)
        if not path.is_dir():
            return "ERROR: Not a directory. Use delete_file instead."
        import shutil
        shutil.rmtree(path)
        return f"Deleted directory {path}"

    async def _glob_files(self, args: dict) -> str:
        base = self.work_dir
        if args.get("path"):
            base = _check_path(self.work_dir, args["path"])
        pattern = args.get("pattern", "")
        matches = sorted(base.glob(pattern))
        if not matches:
            return "No matches found"
        return "\n".join(str(m.relative_to(self.work_dir)) for m in matches)

    async def _grep_files(self, args: dict) -> str:
        pattern = args.get("pattern", "")
        include = args.get("include", "*")
        base = self.work_dir
        if args.get("path"):
            base = _check_path(self.work_dir, args["path"])
        matches = sorted(base.rglob(include))
        results = []
        for p in matches:
            if not p.is_file() or _is_binary(p):
                continue
            try:
                text = p.read_text(encoding="utf-8", errors="replace")
                for i, line in enumerate(text.splitlines(), 1):
                    if re.search(pattern, line):
                        rel = p.relative_to(self.work_dir)
                        results.append(f"{rel}:{i}: {line.strip()[:120]}")
            except (OSError, ValueError):
                pass
        if not results:
            return "No matches found"
        return "\n".join(results[:200])

    async def _get_terminal(self, terminal_id: int) -> TerminalSession:
        if terminal_id not in self._terminals:
            if len(self._terminals) >= 5:
                raise RuntimeError("Maximum 5 concurrent terminals")
            term = TerminalSession(terminal_id)
            await term.start()
            self._terminals[terminal_id] = term
        return self._terminals[terminal_id]

    async def _terminal_send(self, args: dict) -> str:
        tid = args.get("terminal_id", 0) or 0
        command = args.get("command", "")
        term = await self._get_terminal(tid)
        await term.send(command)
        return f"Sent to terminal {tid}: {command[:80]}"

    async def _terminal_read(self, args: dict) -> str:
        tid = args.get("terminal_id", 0) or 0
        if tid not in self._terminals:
            return "No output (terminal not started)"
        term = self._terminals[tid]
        output = await term.read_output()
        lines = output.splitlines()
        return f"[dim]{len(lines)} lines read[/dim]\n{output[-2000:]}"

    async def _terminal_stop(self, args: dict) -> str:
        tid = args.get("terminal_id", 0) or 0
        if tid not in self._terminals:
            return "Terminal not running"
        term = self._terminals.pop(tid)
        await term.stop()
        return f"Terminal {tid} stopped"

    async def _todo_create(self, args: dict) -> str:
        name = args.get("name", "default")
        items = args.get("items", []) or []
        todo_items = [TodoItem(description=item) for item in items]
        self.session.todos[name] = TodoList(name=name, items=todo_items)
        return f"Todo list '{name}' created with {len(items)} items"

    async def _todo_check(self, args: dict) -> str:
        list_name = args.get("list_name", "default")
        idx = args.get("index", 0) or 0
        tl = self.session.todos.get(list_name)
        if not tl:
            return f"ERROR: Todo list '{list_name}' not found"
        if idx < 0 or idx >= len(tl.items):
            return f"ERROR: Index {idx} out of range (0-{len(tl.items) - 1})"
        tl.items[idx].completed = True
        item = tl.items[idx]
        return f"Checked: {item.description}"

    async def _plan_create(self, args: dict) -> str:
        name = args.get("name", "plan")
        content = args.get("content", "")
        self.session.plans[name] = PlanDocument(name=name, content=content)
        return f"Plan '{name}' updated"

    async def _bit_checkpoint(self, args: dict) -> str:
        description = args.get("description", "checkpoint")
        snapshots = {}
        for p in self.work_dir.rglob("*"):
            if not p.is_file():
                continue
            if _is_binary(p):
                continue
            if _is_gitignored(p, self.work_dir):
                continue
            try:
                size = p.stat().st_size
                if size > 1_000_000:
                    continue
                rel = str(p.relative_to(self.work_dir))
                snapshots[rel] = p.read_text(encoding="utf-8")
            except (OSError, ValueError):
                continue
        next_id = len(self.session.bit_checkpoints) + 1
        cp = BitCheckpoint(
            checkpoint_id=next_id,
            description=description,
            created_at=__import__("datetime").datetime.now(
                __import__("datetime").timezone.utc
            ).isoformat(),
            file_snapshots=snapshots,
            conversation_length=len(self.session.messages),
        )
        self.session.bit_checkpoints.append(cp)
        return f"Checkpoint #{next_id} \"{description}\" ({len(snapshots)} files)"

    async def _bit_diff(self, args: dict) -> str:
        cid = args.get("checkpoint_id", 0) or 0
        rel_path = args.get("path", "")
        cp = None
        for bc in self.session.bit_checkpoints:
            if bc.checkpoint_id == cid:
                cp = bc
                break
        if not cp:
            return f"ERROR: Checkpoint #{cid} not found"
        snapshot_content = cp.file_snapshots.get(rel_path)
        if snapshot_content is None:
            return f"ERROR: '{rel_path}' not in checkpoint #{cid}"
        current_path = _check_path(self.work_dir, rel_path)
        current_content = current_path.read_text(encoding="utf-8") if current_path.exists() else ""
        diff = difflib.unified_diff(
            snapshot_content.splitlines(keepends=True),
            current_content.splitlines(keepends=True),
            fromfile=f"checkpoint/{rel_path}",
            tofile=f"current/{rel_path}",
        )
        return "".join(diff) or "(identical)"

    async def _bit_restore(self, args: dict) -> str:
        cid = args.get("checkpoint_id", 0) or 0
        cp = None
        for bc in self.session.bit_checkpoints:
            if bc.checkpoint_id == cid:
                cp = bc
                break
        if not cp:
            return f"ERROR: Checkpoint #{cid} not found"
        for rel, content in cp.file_snapshots.items():
            path = _check_path(self.work_dir, rel)
            safe_write(path, content)
        self.session.messages = self.session.messages[:cp.conversation_length]
        return f"Restored checkpoint #{cid} ({len(cp.file_snapshots)} files, {cp.conversation_length} messages)"

    async def _bit_undo_file(self, args: dict) -> str:
        rel_path = args.get("path", "")
        for cp in reversed(self.session.bit_checkpoints):
            content = cp.file_snapshots.get(rel_path)
            if content is not None:
                path = _check_path(self.work_dir, rel_path)
                safe_write(path, content)
                return f"Restored {rel_path} from checkpoint #{cp.checkpoint_id}"
        return f"ERROR: '{rel_path}' not found in any checkpoint"

    async def _spawn_subagent(self, args: dict) -> str:
        task = args.get("task", "")
        if not task:
            return "ERROR: No task provided"
        async with self._subagent_semaphore:
            from beta_agent.core.agent import Agent
            sub_agent = Agent(
                work_dir=self.work_dir,
                session=SessionState.create(
                    name=f"subagent-{id(self)}",
                    model=self.session.model,
                    provider=self.session.provider,
                ),
                renderer=self.renderer,
                config={
                    "max_tool_iterations": self.session.max_tool_iterations,
                    "provider": self.session.provider,
                    "model": self.session.model,
                },
            )
            sub_agent.session.messages.append(
                Message(role="user", content=task).to_dict()
            )
            try:
                result = await sub_agent.run_turn(task)
                return str(result or "(no output)")
            except Exception as e:
                return f"ERROR: Sub-agent failed: {e}"

    async def _skill_load(self, args: dict) -> str:
        name = args.get("name", "")
        if not name:
            return "ERROR: No skill name provided"
        skill_path = SKILLS_DIR / f"{name}.md"
        if not skill_path.exists():
            available = ", ".join(get_skill_names())
            return f"ERROR: Skill '{name}' not found. Available: {available or '(none)'}"
        if name not in self.session.loaded_skills:
            self.session.loaded_skills.append(name)
        return f"Loaded skill: {name}"

    async def _skill_unload(self, args: dict) -> str:
        name = args.get("name", "")
        if name in self.session.loaded_skills:
            self.session.loaded_skills.remove(name)
            return f"Unloaded skill: {name}"
        return f"ERROR: Skill '{name}' is not loaded"

    async def cleanup(self) -> None:
        for term in list(self._terminals.values()):
            await term.stop()
        self._terminals.clear()
