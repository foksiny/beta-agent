# β beta-agent

A powerful autonomous coding assistant CLI. Beta Agent reads and writes files, runs terminal commands, searches code, manages tasks and plans, creates version checkpoints, and delegates to sub-agents — all through a terminal-native interface.

## Quick Start

```bash
pip install -e .
beta-agent
```

Set your API key via environment variable:

```bash
# PowerShell
$env:ANTHROPIC_API_KEY="sk-ant-..."
# or OpenRouter
$env:OPENROUTER_API_KEY="sk-or-..."
```

Or run `/config` inside the app for the interactive setup wizard.

## Usage

```
β beta-agent  ·  claude-sonnet-4  ·  normal mode  ·  session: default

Type /help for commands, /goal for deep mode, or just start talking.
─────────────────────────────────────────────────────────────────────
> write a fibonacci function in python
```

### Goal Mode

```
> /goal build a full-stack todo app with React and FastAPI
  ⚡ goal mode  ·  PHASE 1 — BRAINSTORM
```

Goal mode activates a 6-phase autonomous process: **Brainstorm** → **Deep Reasoning** → **Research & Decide** → **Plan** → **Execute** → **Review & Polish**. The agent works through each phase systematically, creating checkpoints before risky changes and running tests after each milestone.

### YOLO Mode

```
beta-agent --yolo
```

Disables all confirmation prompts for destructive operations.

## Commands

| Command | Description |
|---------|-------------|
| `/help` | Show all commands |
| `/new [name]` | Start a new session |
| `/sessions` | List all saved sessions |
| `/switch <name>` | Switch to a different session |
| `/delete <name>` | Delete a session |
| `/config` | Interactive setup (provider, model, API key) |
| `/undo` | Restore most recent checkpoint |
| `/goal <objective>` | Enter goal mode with a 6-phase process |
| `/yolo` | Disable confirmation prompts |
| `/normal` | Re-enable confirmation prompts |
| `/clear` | Clear terminal |
| `/todo` | Show all todo lists |
| `/plan` | Show all plan documents |
| `/model [name]` | Show or change the model |
| `/provider [name]` | Show or change the provider |
| `/max_tools [N]` | Show or set max tool iterations |
| `/skill add <path>` | Install a skill file |
| `/skill list` | List loaded and available skills |
| `/skill load <name>` | Load a skill |
| `/skill unload <name>` | Unload a skill |
| `/bit` | List all checkpoints |
| `/bit delete <id>` | Delete a checkpoint |
| `/think` | Toggle expanded thinking display |
| `/exit` | Save and quit |

## Options

```
beta-agent [OPTIONS]

--dir, -d       PATH    Working directory (default: cwd)
--yolo                  Start in YOLO mode
--session, -s   TEXT    Load a specific session
--provider      TEXT    Override provider
--model         TEXT    Override model
--add-skill, -as PATH   Install a skill and exit
--help                  Show help
```

## Providers

| Provider | Env Variable | Default Models |
|----------|-------------|----------------|
| `anthropic` | `ANTHROPIC_API_KEY` | claude-sonnet-4, claude-opus-4 |
| `openrouter` | `OPENROUTER_API_KEY` | All models with context > 4096 |
| `openai` | `OPENAI_API_KEY` | gpt-4o, gpt-4o-mini |
| `gemini` | `GEMINI_API_KEY` | gemini-2.0-flash, gemini-1.5-pro |
| `custom` | `CUSTOM_API_KEY` | Any OpenAI-compatible endpoint |

All providers are implemented via raw `httpx` — no SDK dependencies.

## Tools

The agent has access to 20 built-in tools:

**File operations:** `read_file`, `write_file`, `edit_file`, `delete_file`, `delete_dir`

**Search:** `glob_files`, `grep_files`

**Terminal:** `terminal_send`, `terminal_read`, `terminal_stop` (up to 5 concurrent shells)

**Task management:** `todo_create`, `todo_check`, `plan_create`

**Version control (bit):** `bit_checkpoint`, `bit_diff`, `bit_restore`, `bit_undo_file`

**Delegation:** `spawn_subagent` (up to 5 concurrent sub-agents)

**Skills:** `skill_load`, `skill_unload`

## Configuration

Config is stored at `~/.beta-agent/config.json`:

```json
{
  "provider": "anthropic",
  "model": "claude-sonnet-4",
  "api_keys": {},
  "mode": "normal",
  "thinking_level": "medium",
  "max_subagents": 5,
  "max_tool_iterations": 50,
  "max_tokens": 0,
  "max_turn_time": 600,
  "stream_idle_timeout": 120
}
```

## Sessions

Sessions are auto-saved to `~/.beta-agent/sessions/` after every turn. Use `/sessions`, `/switch`, `/new`, and `/delete` to manage them.

## Skills

Skills are markdown files stored in `~/.beta-agent/skills/`. Each file becomes a named skill that can be loaded into the system prompt:

```bash
beta-agent --add-skill my-guide.md
# or inside the app:
/skill add /path/to/skill.md
/skill load my-guide
```

## Checkpoints (Bit)

The `bit_checkpoint` tool snapshots all non-binary, non-gitignored files under the working directory. Checkpoints allow you to undo changes:

```
/undo              # restore most recent checkpoint
/bit               # list all checkpoints
/bit delete 3      # delete checkpoint #3
```

## Prompt History

Your input history is saved to `~/.beta-agent/prompt_history.txt` and persists across sessions. Use **↑**/**↓** to recall previous prompts.

## Project Structure

```
beta_agent/
├── __init__.py
├── __main__.py              # CLI entry point
├── cli/
│   ├── app.py               # REPL loop, slash commands, key bindings
│   └── renderer.py          # Terminal output: streaming, panels, spinner
├── core/
│   ├── agent.py             # System prompt, tool dispatch, orchestration
│   └── sessions.py          # SessionState dataclass, save/restore
├── tools/
│   ├── definitions.py       # Tool schemas (JSON Schema)
│   └── executor.py          # Tool execution: file ops, shell, bit, skills
├── providers/
│   ├── base.py              # BaseProvider ABC, StreamChunk, types
│   ├── anthropic.py
│   ├── openrouter.py
│   ├── openai_provider.py
│   ├── gemini.py
│   └── custom.py
└── config/
    └── settings.py          # Config load/save, defaults, provider factory
```

## License

MIT
