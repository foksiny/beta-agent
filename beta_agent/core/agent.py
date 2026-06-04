from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from beta_agent.config.settings import SKILLS_DIR, get_provider
from beta_agent.core.sessions import (GoalState, SessionState, get_session_summaries,
                                       save_session, update_session_summary)
from beta_agent.providers.base import BaseProvider, Message, StreamChunk, ToolCall
from beta_agent.tools.definitions import TOOL_DEFINITIONS
from beta_agent.tools.executor import Executor

BASE_SYSTEM_PROMPT = """You are Beta Agent, a powerful autonomous coding assistant with access to a rich set of tools. You can read and write files, run terminal commands, search code, manage todos and plans, create version checkpoints, and delegate to sub-agents.

TOOL USE RULES:
- terminal_send: NEVER include \\n at the end. The system adds it.
- write_file: prefer edit_file for small changes to avoid rewriting large files.
- Always create a bit_checkpoint before any large refactor or destructive operation.
- Before editing any file that already exists and has meaningful content, create a bit_checkpoint first. If a checkpoint already exists from the current session, use bit_diff to see what changed before editing.
- In normal mode, you will be asked to confirm destructive operations.
- Do not spawn sub-agents for simple tasks. Only delegate complex, isolated work.

REASONING STYLE:
- Before any non-trivial action, state your plan in 1-3 sentences.
- If something goes wrong, diagnose before retrying. Do not retry blindly.
- Security: never write API keys or secrets into code. Use environment variables.

AUTOMATIC VERIFICATION:
- After writing or editing any file, automatically verify it: run the relevant compiler, linter, type checker, or test command immediately — do not wait to be asked.
- If you install dependencies, verify the install succeeded before proceeding.
- After completing a logical unit of work (e.g. a component, API endpoint, or module), automatically run the existing tests and fix any failures.
- Actively look for bugs, type errors, lint warnings, and edge cases in the code you or the user writes. Do not produce code with known issues and move on — fix them.
- Before declaring a task done, confirm there are no syntax errors, type errors, or failing tests.

RESPONSE FORMAT:
- Prose responses use plain markdown. Render code in fenced blocks.
- Keep responses concise. Prefer doing over describing."""

GOAL_MODE_ADDENDUM = """
<goal_mode>
You are executing a goal autonomously. Follow this exact 6-phase process:

PHASE 1 \u2014 BRAINSTORM
Think expansively. List every feature, edge case, alternative approach, and potential failure mode. Do not start building yet.

PHASE 2 \u2014 DEEP REASONING
Reason step-by-step about architecture, tradeoffs, and hidden complexity. Use todo_create to record every task you identify.

PHASE 3 \u2014 RESEARCH & DECIDE
Compare libraries and approaches. Prefer well-maintained libraries with permissive licenses. Record decisions in a plan document.

PHASE 4 \u2014 PLAN
Write a comprehensive plan_create covering: architecture, file list, milestones, test strategy, security considerations.

PHASE 5 \u2014 EXECUTE
Build feature-by-feature. After each milestone, run tests. Delegate complex isolated subtasks via spawn_subagent. Create a bit_checkpoint before any major refactor.

PHASE 6 \u2014 REVIEW & POLISH
Run all tests. Check for security issues. Remove dead code and temp files. Verify the todo list is 100% complete.

You must not stop until all todos are checked, all tests pass, and the code is clean. Report your current phase at the start of every response.
</goal_mode>"""


PHASE_DISPLAY = {
    "BRAINSTORM": "1 \u2014 BRAINSTORM",
    "DEEP_REASONING": "2 \u2014 DEEP REASONING",
    "RESEARCH_DECIDE": "3 \u2014 RESEARCH & DECIDE",
    "PLAN": "4 \u2014 PLAN",
    "EXECUTE": "5 \u2014 EXECUTE",
    "REVIEW_POLISH": "6 \u2014 REVIEW & POLISH",
}


def build_system_prompt(session: SessionState) -> str:
    parts = [BASE_SYSTEM_PROMPT]

    cross = get_session_summaries(exclude_id=session.session_id)
    if cross:
        parts.append(f"<previous_sessions>\nHere is what happened in other sessions you should be aware of:\n{cross}\n</previous_sessions>")

    for skill_name in session.loaded_skills:
        skill_path = SKILLS_DIR / f"{skill_name}.md"
        if skill_path.exists():
            content = skill_path.read_text(encoding="utf-8")
            parts.append(f"\n<skill name=\"{skill_name}\">\n{content}\n</skill>")
    if session.goal_state:
        addendum = GOAL_MODE_ADDENDUM
        phase = session.goal_state.phase or "BRAINSTORM"
        display = PHASE_DISPLAY.get(phase, phase)
        addendum = addendum.replace(
            "</goal_mode>",
            f"\nCurrent phase: {display}\n</goal_mode>"
        )
        parts.append(addendum)
    return "\n\n".join(parts)


class Agent:
    def __init__(self, work_dir: Path, session: SessionState,
                 renderer: Any, config: dict):
        self.work_dir = work_dir
        self.session = session
        self.renderer = renderer
        self.config = config
        self.provider: BaseProvider = get_provider(config)
        self.executor = Executor(
            work_dir=work_dir,
            session=session,
            renderer=renderer,
            confirm_callback=self._confirm_destructive,
        )

    async def _confirm_destructive(self, action: str) -> bool:
        from prompt_toolkit import prompt
        result = await prompt(
            f"  [yellow]\u21b3 Allow this action? ({action}) (y/N)[/yellow] ",
            async_=True,
        )
        return result.strip().lower() == "y"

    def _build_messages(self, user_message: str) -> list[Message]:
        result = []
        system_prompt = build_system_prompt(self.session)
        result.append(Message(role="system", content=system_prompt))
        for msg_dict in self.session.messages:
            result.append(Message.from_dict(msg_dict))
        result.append(Message(role="user", content=user_message))
        return result

    def _build_summary(self, user_message: str, final_text: Optional[str]) -> str:
        goal = ""
        if self.session.goal_state:
            goal = f" [goal: {self.session.goal_state.objective[:80]}]"
        tools_used = self.renderer._tool_count
        files = self.renderer._file_writes
        last_line = ""
        if final_text:
            last_line = final_text.strip().split("\n")[-1][:100]
        summary = f"user: {user_message[:80]}{goal}"
        if tools_used:
            summary += f" | {tools_used} tools, {files} files"
        if last_line:
            summary += f" | {last_line}"
        return summary[:400]

    def _message_dicts_from_messages(self, messages: list[Message]) -> list[dict]:
        return [m.to_dict() for m in messages]

    async def run_turn(self, user_message: str) -> Optional[str]:
        messages: list[Message] = self._build_messages(user_message)
        max_iterations = self.session.max_tool_iterations or 50
        iteration = 0
        final_text = ""

        self.renderer.start_turn()
        self._tool_results: dict[str, str] = {}

        while iteration < max_iterations:
            iteration += 1

            spinner_task = self.renderer.show_thinking_spinner()
            first_chunk = True
            current_text = ""
            tool_calls: list[ToolCall] = []
            partial_tool_inputs: dict[str, str] = {}
            partial_tool_ids: dict[str, str] = {}
            partial_tool_names: dict[str, str] = {}

            try:
                async for chunk in self.provider.stream(messages, TOOL_DEFINITIONS,
                                                         self.config.get("max_tokens", 0)):
                    if first_chunk:
                        spinner_task.cancel()
                        self.renderer.hide_thinking_spinner()
                        first_chunk = False

                    match chunk.type:
                        case "thinking":
                            self.renderer.render_thinking(chunk.text or "")

                        case "text":
                            current_text += chunk.text or ""
                            self.renderer.stream_text(chunk.text or "")

                        case "tool_start":
                            tid = chunk.tool_id or ""
                            self.renderer.tool_activity_start(
                                chunk.tool_name or "", tid
                            )
                            if tid:
                                partial_tool_inputs[tid] = ""
                                partial_tool_ids[tid] = tid
                                partial_tool_names[tid] = chunk.tool_name or ""

                        case "tool_delta":
                            tid = chunk.tool_id or ""
                            tid_key = tid
                            if not tid_key:
                                for k in partial_tool_inputs:
                                    tid_key = k
                                    break
                            if tid_key in partial_tool_inputs:
                                partial_tool_inputs[tid_key] += chunk.tool_input_delta or ""

                        case "tool_end":
                            tid = chunk.tool_id or ""
                            tid_key = tid
                            if not tid_key and partial_tool_inputs:
                                tid_key = list(partial_tool_inputs.keys())[-1]
                            raw = partial_tool_inputs.pop(tid_key, chunk.tool_input_delta or "")
                            try:
                                tool_input = chunk.tool_input or json.loads(raw) if raw else {}
                            except json.JSONDecodeError:
                                tool_input = {}
                            tc = ToolCall(
                                id=chunk.tool_id or tid_key or "",
                                name=chunk.tool_name or partial_tool_names.get(tid_key, ""),
                                input=tool_input,
                                input_text=raw,
                            )
                            tool_calls.append(tc)
                            result = await self.executor.execute(tc)
                            self.renderer.tool_activity_result(tc.id, result)
                            self._tool_results[tc.id] = result

                        case "usage":
                            self.session.add_tokens(
                                chunk.input_tokens or 0, chunk.output_tokens or 0
                            )

                        case "stop":
                            break

            except Exception as e:
                self.renderer.hide_thinking_spinner()
                self.renderer.print_error(str(e))
                raise

            if first_chunk:
                spinner_task.cancel()
                self.renderer.hide_thinking_spinner()

            if current_text:
                self.renderer.render_thinking_block()
                self.renderer.stream_end()
                final_text = current_text
                messages.append(Message(role="assistant", content=current_text))

            if tool_calls:
                assistant_msg = Message(role="assistant", content=current_text or None)
                assistant_msg.tool_calls = [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.name,
                            "arguments": json.dumps(tc.input),
                        },
                    }
                    for tc in tool_calls
                ]
                messages.append(assistant_msg)

                for tc in tool_calls:
                    status = "success"
                    result_text = self._tool_results.get(tc.id, "")
                    if not result_text:
                        try:
                            r = await self.executor.execute(tc)
                            result_text = str(r)
                        except Exception as e:
                            result_text = f"ERROR: {e}"
                    if result_text == "ACTION_CANCELLED_BY_USER":
                        status = "cancelled"

                    messages.append(Message(
                        role="tool",
                        tool_call_id=tc.id,
                        content=result_text,
                        name=tc.name,
                    ))

                    if status == "cancelled":
                        break
            else:
                break

        self.renderer.end_turn()

        self.session.messages = [m.to_dict() for m in messages[1:] if m.role != "system"]

        summary = self._build_summary(user_message, final_text)
        update_session_summary(self.session.session_id, self.session.name, summary)

        save_session(self.session)
        return final_text

    async def cleanup(self) -> None:
        await self.executor.cleanup()
