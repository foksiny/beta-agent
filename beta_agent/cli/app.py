from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Optional

from prompt_toolkit import PromptSession
from prompt_toolkit.completion import WordCompleter, PathCompleter, Completer, Completion
from prompt_toolkit.history import FileHistory
from prompt_toolkit.key_binding import KeyBindings
from rich.console import Console
from rich.table import Table
from rich.tree import Tree

from beta_agent.cli.renderer import Renderer
from beta_agent.config.settings import (
    BETA_AGENT_DIR,
    CONFIG_PATH,
    load_config,
    save_config,
    resolve_api_key,
    get_provider,
    install_skill,
    list_available_skills,
    get_skill_names,
)
from beta_agent.core.agent import Agent
from beta_agent.core.sessions import (
    GoalState,
    SessionState,
    delete_session,
    list_sessions,
    load_session,
    save_session,
)
from beta_agent.providers.base import ProviderError


SLASH_COMMANDS = [
    "/help", "/new", "/sessions", "/switch", "/delete",
    "/config", "/undo", "/goal", "/yolo", "/normal",
    "/clear", "/todo", "/plan", "/model", "/provider",
    "/max_tools", "/skill", "/bit", "/think", "/exit",
]


class BetaAgentApp:
    def __init__(self, work_dir: Path, yolo: bool = False,
                 session_id: Optional[str] = None,
                 provider_override: Optional[str] = None,
                 model_override: Optional[str] = None):
        self.work_dir = work_dir
        self.renderer = Renderer()
        self.config = load_config()
        self._agent: Optional[Agent] = None

        if provider_override:
            self.config["provider"] = provider_override
        if model_override:
            self.config["model"] = model_override
        if yolo:
            self.config["mode"] = "yolo"

        self._init_session(session_id)
        self._init_agent()

    def _init_session(self, session_id: Optional[str] = None) -> None:
        if session_id:
            loaded = load_session(session_id)
            if loaded:
                self.session = loaded
                return
        self.session = SessionState.create(
            name="default",
            model=self.config.get("model", "claude-sonnet-4"),
            provider=self.config.get("provider", "anthropic"),
            mode=self.config.get("mode", "normal"),
        )

    def _init_agent(self) -> None:
        try:
            self._agent = Agent(
                work_dir=self.work_dir,
                session=self.session,
                renderer=self.renderer,
                config=self.config,
            )
        except ValueError as e:
            self.renderer.print_error(str(e))
            self._agent = None

    @property
    def agent(self) -> Agent:
        if self._agent is None:
            raise RuntimeError("Agent not initialized (missing API key?)")
        return self._agent

    def _rebuild_provider(self) -> None:
        self._init_agent()

    async def run(self) -> None:
        self.renderer.render_banner(
            model=self.session.model,
            mode=self.session.mode,
            session=self.session.name,
        )

        kb = KeyBindings()

        @kb.add("enter")
        def submit(event: Any) -> None:
            event.current_buffer.validate_and_handle()

        @kb.add("escape", "enter")
        def newline(event: Any) -> None:
            event.current_buffer.insert_text("\n")

        @kb.add("c-c")
        def cancel(event: Any) -> None:
            event.current_buffer.text = ""

        slash_completer = _BetaAgentCompleter()
        history_path = BETA_AGENT_DIR / "prompt_history.txt"
        history = FileHistory(str(history_path))

        prompt_session = PromptSession[str](
            "> ",
            key_bindings=kb,
            completer=slash_completer,
            complete_while_typing=True,
            multiline=False,
            history=history,
        )

        while True:
            try:
                user_input = await prompt_session.prompt_async()
            except (EOFError, KeyboardInterrupt):
                continue

            text = user_input.strip()
            if not text:
                continue

            if text.startswith("/"):
                await self._handle_slash_command(text)
                continue

            if self._agent is None:
                self.renderer.print_error("Agent not initialized. Run /config first.")
                continue

            try:
                await self.agent.run_turn(text)
            except ProviderError as e:
                self.renderer.print_error(str(e))
            except Exception as e:
                self.renderer.print_error(f"Error: {e}")

    async def _handle_slash_command(self, cmd: str) -> None:
        parts = cmd.split(maxsplit=1)
        command = parts[0].lower()
        arg = parts[1] if len(parts) > 1 else ""

        handler_map = {
            "/help": self._cmd_help,
            "/new": self._cmd_new,
            "/sessions": self._cmd_sessions,
            "/switch": self._cmd_switch,
            "/delete": self._cmd_delete,
            "/config": self._cmd_config,
            "/undo": self._cmd_undo,
            "/goal": self._cmd_goal,
            "/yolo": self._cmd_yolo,
            "/normal": self._cmd_normal,
            "/clear": self._cmd_clear,
            "/todo": self._cmd_todo,
            "/plan": self._cmd_plan,
            "/model": self._cmd_model,
            "/provider": self._cmd_provider,
            "/max_tools": self._cmd_max_tools,
            "/skill": self._cmd_skill,
            "/bit": self._cmd_bit,
            "/think": self._cmd_think,
            "/exit": self._cmd_exit,
        }

        handler = handler_map.get(command)
        if handler:
            await handler(arg)
        else:
            from prompt_toolkit import prompt as pt_prompt
            self.renderer.print_error(f"Unknown command: {command}. Type /help.")

    async def _cmd_help(self, arg: str) -> None:
        table = Table(title="Commands", box=None, padding=(0, 2))
        table.add_column("Command", style="bold cyan", no_wrap=True)
        table.add_column("Description", style="dim")
        commands = [
            ("/help", "Show this help"),
            ("/new [name]", "Start a new session"),
            ("/sessions", "List all sessions"),
            ("/switch <name>", "Switch to a session"),
            ("/delete <name>", "Delete a session"),
            ("/config", "Configure provider/model/key"),
            ("/undo", "Restore most recent checkpoint"),
            ("/goal <obj>", "Enter goal mode"),
            ("/yolo", "Enable yolo mode (no confirmations)"),
            ("/normal", "Disable yolo mode"),
            ("/clear", "Clear terminal"),
            ("/todo", "Show todo lists"),
            ("/plan", "Show plan documents"),
            ("/model [name]", "Show or set model"),
            ("/provider [name]", "Show or set provider"),
            ("/max_tools [N]", "Show or set max tool iterations"),
            ("/skill add|list|load|unload", "Manage skills"),
            ("/bit [delete <id>]", "Manage checkpoints"),
            ("/think", "Toggle expanded thinking display"),
            ("/exit", "Exit beta-agent"),
        ]
        for cmd, desc in commands:
            table.add_row(cmd, desc)
        self.renderer.console.print(table)

    async def _cmd_new(self, arg: str) -> None:
        save_session(self.session)
        name = arg.strip() or "default"
        self.session = SessionState.create(
            name=name,
            model=self.session.model,
            provider=self.session.provider,
            mode=self.session.mode,
        )
        self._rebuild_provider()
        self.renderer.render_banner(
            model=self.session.model,
            mode=self.session.mode,
            session=self.session.name,
        )
        self.renderer.print_success(f"New session '{name}' created")

    async def _cmd_sessions(self, arg: str) -> None:
        sessions = list_sessions()
        if not sessions:
            self.renderer.print_info("No saved sessions")
            return
        table = Table(box=None, padding=(0, 2))
        table.add_column("ID", style="bold cyan", no_wrap=True)
        table.add_column("Name", style="bold white")
        table.add_column("Created", style="dim")
        table.add_column("Messages", style="dim")
        for s in sessions:
            created = s.get("created_at", "")[:19] if s.get("created_at") else ""
            table.add_row(
                s.get("session_id", ""),
                s.get("name", ""),
                created.replace("T", " "),
                str(s.get("message_count", 0)),
            )
        self.renderer.console.print(table)

    async def _cmd_switch(self, arg: str) -> None:
        if not arg.strip():
            self.renderer.print_error("Usage: /switch <name>")
            return
        save_session(self.session)
        sessions = list_sessions()
        target = None
        for s in sessions:
            if s.get("name") == arg.strip() or s.get("session_id") == arg.strip():
                target = s.get("session_id")
                break
        if not target:
            self.renderer.print_error(f"Session '{arg}' not found")
            return
        loaded = load_session(target)
        if loaded:
            self.session = loaded
            self._rebuild_provider()
            self.renderer.render_banner(
                model=self.session.model,
                mode=self.session.mode,
                session=self.session.name,
            )
            if self.session.goal_state:
                self.renderer.render_goal_phase(self.session.goal_state.phase)
            self.renderer.print_success(f"Switched to session '{self.session.name}'")
        else:
            self.renderer.print_error(f"Failed to load session '{arg}'")

    async def _cmd_delete(self, arg: str) -> None:
        if not arg.strip():
            self.renderer.print_error("Usage: /delete <name>")
            return
        from prompt_toolkit import prompt as pt_prompt
        result = await pt_prompt(
            f"  Delete session '{arg}'? (y/N) ",
            async_=True,
        )
        if result.strip().lower() != "y":
            self.renderer.print_info("Cancelled")
            return
        sessions = list_sessions()
        target_id = None
        for s in sessions:
            if s.get("name") == arg.strip() or s.get("session_id") == arg.strip():
                target_id = s.get("session_id")
                break
        if target_id and delete_session(target_id):
            self.renderer.print_success(f"Deleted session '{arg}'")
        else:
            self.renderer.print_error(f"Session '{arg}' not found")

    async def _cmd_config(self, arg: str) -> None:
        from prompt_toolkit import prompt as pt_prompt

        provider = await pt_prompt(
            f"Provider [{self.config.get('provider', 'anthropic')}]: ",
            async_=True,
        )
        if provider.strip():
            self.config["provider"] = provider.strip()

        p_key = self.config["provider"]
        try:
            prov = get_provider(self.config)
            models = await prov.list_models()
        except (ValueError, Exception):
            models = []

        if models:
            self.renderer.print_info(f"Available models: {', '.join(models[:10])}")
        model = await pt_prompt(
            f"Model [{self.config.get('model', 'claude-sonnet-4')}]: ",
            async_=True,
        )
        if model.strip():
            self.config["model"] = model.strip()

        current_key = resolve_api_key(self.config, p_key)
        key_prompt = "API key"
        if current_key:
            key_prompt += " (leave empty to keep current)"
        key_prompt += ": "
        api_key = await pt_prompt(key_prompt, async_=True, is_password=True)
        if api_key.strip():
            if "api_keys" not in self.config:
                self.config["api_keys"] = {}
            self.config["api_keys"][p_key] = api_key.strip()

        save_config(self.config)
        self.session.model = self.config["model"]
        self.session.provider = self.config["provider"]
        self._rebuild_provider()
        self.renderer.print_success("Configuration saved")

    async def _cmd_undo(self, arg: str) -> None:
        if not self.session.bit_checkpoints:
            self.renderer.print_error("No checkpoints to restore")
            return
        last = self.session.bit_checkpoints[-1]
        from beta_agent.tools.executor import Executor
        exec = Executor(self.work_dir, self.session, self.renderer)
        result = await exec._bit_restore({"checkpoint_id": last.checkpoint_id})
        self.renderer.print_info(result)

    async def _cmd_goal(self, arg: str) -> None:
        if not arg.strip():
            self.renderer.print_error("Usage: /goal <objective>")
            return
        self.session.goal_state = GoalState(
            objective=arg.strip(),
            phase="BRAINSTORM",
        )
        self._rebuild_provider()
        self.renderer.render_goal_phase(self.session.goal_state.phase)
        try:
            await self.agent.run_turn(f"Objective: {arg.strip()}")
        except Exception as e:
            self.renderer.print_error(f"Goal execution error: {e}")

    async def _cmd_yolo(self, arg: str) -> None:
        self.session.mode = "yolo"
        self.config["mode"] = "yolo"
        self.renderer.print_warning("YOLO mode enabled - destructive actions will not require confirmation")

    async def _cmd_normal(self, arg: str) -> None:
        self.session.mode = "normal"
        self.config["mode"] = "normal"
        self.renderer.print_info("Normal mode restored - confirmations required for destructive actions")

    async def _cmd_clear(self, arg: str) -> None:
        self.renderer.clear()

    async def _cmd_todo(self, arg: str) -> None:
        if not self.session.todos:
            self.renderer.print_info("No todo lists")
            return
        for name, tl in self.session.todos.items():
            tree = Tree(f"[bold]{name}[/]")
            for item in tl.items:
                status = "\u2611" if item.completed else "\u2610"
                tree.add(f"{status} {item.description}")
            self.renderer.console.print(tree)

    async def _cmd_plan(self, arg: str) -> None:
        if not self.session.plans:
            self.renderer.print_info("No plan documents")
            return
        for name, plan in self.session.plans.items():
            self.renderer.print_panel(f"Plan: {name}", plan.content)

    async def _cmd_model(self, arg: str) -> None:
        if not arg.strip():
            self.renderer.print_info(f"Current model: {self.session.model}")
            return
        self.session.model = arg.strip()
        self.config["model"] = arg.strip()
        self._rebuild_provider()
        self.renderer.print_success(f"Model set to {arg.strip()}")

    async def _cmd_provider(self, arg: str) -> None:
        if not arg.strip():
            self.renderer.print_info(f"Current provider: {self.session.provider}")
            return
        self.session.provider = arg.strip()
        self.config["provider"] = arg.strip()
        self.session.model = ""
        self.config["model"] = ""
        self._rebuild_provider()
        self.renderer.print_success(f"Provider set to {arg.strip()}")

    async def _cmd_max_tools(self, arg: str) -> None:
        if not arg.strip():
            self.renderer.print_info(f"Max tool iterations: {self.session.max_tool_iterations}")
            return
        try:
            n = int(arg.strip())
            self.session.max_tool_iterations = n
            self.renderer.print_success(f"Max tool iterations set to {n}")
        except ValueError:
            self.renderer.print_error("Usage: /max_tools <number>")

    async def _cmd_skill(self, arg: str) -> None:
        parts = arg.split(maxsplit=1)
        sub = parts[0].lower() if parts else ""
        subarg = parts[1] if len(parts) > 1 else ""

        if sub == "add":
            if not subarg:
                self.renderer.print_error("Usage: /skill add <path>")
                return
            skill_path = Path(subarg).expanduser().resolve()
            if not skill_path.exists():
                self.renderer.print_error(f"File not found: {skill_path}")
                return
            install_skill(skill_path)
            self.renderer.print_success(f"Skill installed: {skill_path.name}")

        elif sub == "list":
            loaded = self.session.loaded_skills
            available = get_skill_names()
            self.renderer.print_info(f"Loaded: {', '.join(loaded) or '(none)'}")
            self.renderer.print_info(f"Available: {', '.join(available) or '(none)'}")

        elif sub == "load":
            if not subarg:
                self.renderer.print_error("Usage: /skill load <name>")
                return
            if subarg in self.session.loaded_skills:
                self.renderer.print_info(f"Skill '{subarg}' already loaded")
                return
            self.session.loaded_skills.append(subarg)
            self._rebuild_provider()
            self.renderer.print_success(f"Loaded skill: {subarg}")

        elif sub == "unload":
            if not subarg:
                self.renderer.print_error("Usage: /skill unload <name>")
                return
            if subarg in self.session.loaded_skills:
                self.session.loaded_skills.remove(subarg)
                self._rebuild_provider()
                self.renderer.print_success(f"Unloaded skill: {subarg}")
            else:
                self.renderer.print_error(f"Skill '{subarg}' is not loaded")

        else:
            self.renderer.print_error("Usage: /skill add|list|load|unload")

    async def _cmd_bit(self, arg: str) -> None:
        parts = arg.split(maxsplit=1)
        sub = parts[0].lower() if parts else ""
        subarg = parts[1] if len(parts) > 1 else ""

        if sub == "delete":
            if not subarg:
                self.renderer.print_error("Usage: /bit delete <id>")
                return
            from prompt_toolkit import prompt as pt_prompt
            result = await pt_prompt(
                f"  Delete checkpoint #{subarg}? (y/N) ",
                async_=True,
            )
            if result.strip().lower() != "y":
                self.renderer.print_info("Cancelled")
                return
            try:
                cid = int(subarg)
                self.session.bit_checkpoints = [
                    bc for bc in self.session.bit_checkpoints
                    if bc.checkpoint_id != cid
                ]
                self.renderer.print_success(f"Deleted checkpoint #{cid}")
            except ValueError:
                self.renderer.print_error("Usage: /bit delete <id>")

        else:
            if not self.session.bit_checkpoints:
                self.renderer.print_info("No checkpoints")
                return
            table = Table(box=None, padding=(0, 2))
            table.add_column("ID", style="bold cyan", no_wrap=True)
            table.add_column("Description", style="bold white")
            table.add_column("Created", style="dim")
            table.add_column("Files", style="dim")
            for bc in self.session.bit_checkpoints:
                created = bc.created_at[:19] if bc.created_at else ""
                table.add_row(
                    str(bc.checkpoint_id),
                    bc.description,
                    created.replace("T", " "),
                    str(len(bc.file_snapshots)),
                )
            self.renderer.console.print(table)

    async def _cmd_think(self, arg: str) -> None:
        self.renderer.toggle_thinking()
        state = "expanded" if self.renderer._thinking_expanded else "collapsed"
        self.renderer.print_info(f"Thinking display: {state}")

    async def _cmd_exit(self, arg: str) -> None:
        save_session(self.session)
        if self._agent:
            await self._agent.cleanup()
        self.renderer.print_info("Goodbye.")
        raise SystemExit(0)


class _BetaAgentCompleter(Completer):
    def get_completions(self, document, complete_event):
        text = document.text_before_cursor

        if text.startswith("/"):
            for cmd in SLASH_COMMANDS:
                if cmd.startswith(text):
                    yield Completion(cmd, start_position=-len(text))

        if "@" in text:
            from prompt_toolkit.completion import PathCompleter
            idx = text.rindex("@")
            prefix = text[idx + 1:]
            pc = PathCompleter()
            for comp in pc.get_completions(document, complete_event):
                yield Completion("@" + comp.text, start_position=-(len(prefix) + 1))
