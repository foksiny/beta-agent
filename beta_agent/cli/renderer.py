from __future__ import annotations

import asyncio
import sys
import time
from typing import Optional

from rich.console import Console
from rich.panel import Panel
from rich.spinner import Spinner
from rich.table import Table
from rich.text import Text
from rich.tree import Tree

PALETTE = {
    "primary": "bold white",
    "secondary": "dim white",
    "accent": "bold cyan",
    "success": "bold green",
    "warning": "bold yellow",
    "error": "bold red",
    "muted": "color(244)",
    "tool_name": "bold magenta",
    "tool_input": "color(73)",
    "tool_output": "color(250)",
    "stream": "white",
    "thinking": "italic color(244)",
}

PHASE_DISPLAY = {
    "BRAINSTORM": "1 \u2014 BRAINSTORM",
    "DEEP_REASONING": "2 \u2014 DEEP REASONING",
    "RESEARCH_DECIDE": "3 \u2014 RESEARCH & DECIDE",
    "PLAN": "4 \u2014 PLAN",
    "EXECUTE": "5 \u2014 EXECUTE",
    "REVIEW_POLISH": "6 \u2014 REVIEW & POLISH",
}

TERMINAL_WIDTH = 100


class Renderer:
    def __init__(self):
        self.console = Console(width=TERMINAL_WIDTH, highlight=False)
        self._turn_start_time: float = 0.0
        self._tool_count: int = 0
        self._file_writes: int = 0
        self._tokens_used: int = 0
        self._streaming_text = ""
        self._thinking_expanded = False
        self._thinking_tokens = 0
        self._thinking_text = ""
        self._spinner_active = False
        self._tool_lines: list[str] = []

    def _clear_line(self) -> None:
        sys.stdout.write("\r\u001b[2K")
        sys.stdout.flush()

    def render_banner(self, model: str, mode: str, session: str) -> None:
        self.console.print(f"\n[bold cyan]\u03b2[/] [bold]beta-agent[/]  [dim]\u00b7[/]  "
                          f"[cyan]{model}[/]  [dim]\u00b7[/]  "
                          f"[yellow]{mode} mode[/]  [dim]\u00b7[/]  "
                          f"[dim]session: {session}[/]\n")
        self.console.print("[dim]Type /help for commands, /goal for deep mode, "
                          "or just start talking.[/]")
        self.console.rule(style="dim")

    def render_user_message(self, text: str) -> None:
        self.console.print(f"\n[bold white]> {text}[/]\n")

    def show_thinking_spinner(self) -> asyncio.Task:
        self._spinner_active = True
        return asyncio.ensure_future(self._animate_spinner())

    async def _animate_spinner(self) -> None:
        chars = "\u280b\u2819\u2839\u2838\u283c\u2834\u2826\u2827\u2807\u280f"
        i = 0
        try:
            while self._spinner_active:
                sys.stdout.write(f"\r  {chars[i]} thinking\u2026")
                sys.stdout.flush()
                i = (i + 1) % len(chars)
                await asyncio.sleep(0.1)
        except asyncio.CancelledError:
            pass
        finally:
            if self._spinner_active:
                self._clear_line()

    def hide_thinking_spinner(self) -> None:
        self._spinner_active = False
        self._clear_line()

    def stream_text(self, text: str) -> None:
        self._streaming_text += text
        sys.stdout.write(text)
        sys.stdout.flush()

    def render_thinking(self, text: str) -> None:
        self._thinking_text += text
        self._thinking_tokens += len(text.split())

    def render_thinking_block(self) -> None:
        if not self._thinking_text:
            return
        if self._thinking_expanded:
            lines = self._thinking_text.strip().split("\n")
            content = "\n  ".join(lines)
            self.console.print(
                f"\n[dim italic]\u25be thinking  ({self._thinking_tokens} tokens)\n  {content}[/dim italic]\n"
            )
        else:
            self.console.print(
                f"\n[dim]\u25b8 thinking  ({self._thinking_tokens} tokens)[/dim]\n"
            )
        self._thinking_text = ""
        self._thinking_tokens = 0

    def toggle_thinking(self) -> None:
        self._thinking_expanded = not self._thinking_expanded

    def stream_end(self) -> None:
        self.console.print()

    def start_turn(self) -> None:
        self._turn_start_time = time.time()
        self._tool_count = 0
        self._file_writes = 0
        self._tokens_used = 0
        self._streaming_text = ""
        self._thinking_text = ""
        self._thinking_tokens = 0
        self._thinking_expanded = False
        self._spinner_active = False
        self._tool_lines = []

    def tool_activity_start(self, tool_name: str, tool_id: str) -> None:
        self.hide_thinking_spinner()
        self._tool_count += 1
        self._tool_lines.append((tool_id, tool_name, "running", ""))

    def tool_activity_delta(self, tool_id: str, input_delta: str) -> None:
        pass

    def tool_activity_result(self, tool_id: str, result: str) -> None:
        line_idx = next((i for i, (tid, *_) in enumerate(self._tool_lines) if tid == tool_id), None)
        if line_idx is None:
            return
        tid, tname, _, _ = self._tool_lines[line_idx]
        result_style = PALETTE["tool_output"]
        display = result[:60].replace("\n", " ")
        if len(result) > 60:
            display += "\u2026"
        if result == "ACTION_CANCELLED_BY_USER":
            self.console.print(
                f"  [{PALETTE['tool_name']}]{tname}[/{PALETTE['tool_name']}]  "
                f"[{PALETTE['warning']}]\u2716 cancelled[/{PALETTE['warning']}]"
            )
        else:
            self.console.print(
                f"  [{PALETTE['tool_name']}]{tname}[/{PALETTE['tool_name']}]  "
                f"[{result_style}]\u2192 {display}[/{result_style}]"
            )
        self._tool_lines[line_idx] = (tid, tname, "done", result)

    def tool_activity_update(self, tool_id: str, tool_name: str, args: str) -> None:
        self.hide_thinking_spinner()
        self._tool_count += 1
        display = args[:60].replace("\n", " ")
        if len(args) > 60:
            display += "\u2026"
        self.console.print(
            f"  [{PALETTE['tool_name']}]{tool_name}[/{PALETTE['tool_name']}]  "
            f"[{PALETTE['tool_input']}]{display}[/{PALETTE['tool_input']}]"
        )
        self._tool_lines.append((tool_id, tool_name, "done", ""))

    def end_turn(self) -> None:
        self.hide_thinking_spinner()
        elapsed = time.time() - self._turn_start_time
        self.console.print(
            f"  [dim]\u2713[/] [dim]{self._tool_count} tools used"
            f"\u00a0\u00b7\u00a0{self._file_writes} files written"
            f"\u00a0\u00b7\u00a0{self._tokens_used} tokens"
            f"  ({elapsed:.1f}s)[/]\n"
        )

    def render_goal_phase(self, phase: str) -> None:
        display = PHASE_DISPLAY.get(phase, phase)
        self.console.print(
            f"  [bold yellow]\u26a1 goal mode[/]  [dim]\u00b7[/]  "
            f"[yellow]PHASE {display}[/]"
        )

    def print_error(self, msg: str) -> None:
        self.console.print(f"[{PALETTE['error']}]\u2716 {msg}[/{PALETTE['error']}]")

    def print_warning(self, msg: str) -> None:
        self.console.print(f"[{PALETTE['warning']}]\u26a0 {msg}[/{PALETTE['warning']}]")

    def print_success(self, msg: str) -> None:
        self.console.print(f"[{PALETTE['success']}]\u2713 {msg}[/{PALETTE['success']}]")

    def print_info(self, msg: str) -> None:
        self.console.print(f"[{PALETTE['secondary']}]{msg}[/{PALETTE['secondary']}]")

    def clear(self) -> None:
        self.console.clear()

    def print_panel(self, title: str, content: str, style: str = "dim") -> None:
        panel = Panel(
            Text(content, style=PALETTE.get(style, style)),
            title=title,
            border_style=style,
        )
        self.console.print(panel)
