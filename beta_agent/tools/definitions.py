TOOL_DEFINITIONS = [
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read the contents of a file. Use for viewing small files or specific sections.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path to the file (relative to working directory)"},
                    "offset": {"type": "integer", "description": "Line number to start reading from (1-indexed)", "default": 1},
                    "limit": {"type": "integer", "description": "Maximum number of lines to read", "default": 2000},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Write content to a file. Creates parent directories if needed. In normal mode, this requires confirmation.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path to the file (relative to working directory)"},
                    "content": {"type": "string", "description": "Full file content to write"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_file",
            "description": "Perform an exact string replacement in a file. Prefer this over write_file for small changes.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path to the file (relative to working directory)"},
                    "old_string": {"type": "string", "description": "The exact text to replace (must exist in file)"},
                    "new_string": {"type": "string", "description": "The replacement text"},
                },
                "required": ["path", "old_string", "new_string"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_file",
            "description": "Delete a single file. Requires confirmation in normal mode.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path to the file (relative to working directory)"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_dir",
            "description": "Delete a directory and all its contents. Requires confirmation in normal mode.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path to the directory (relative to working directory)"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "glob_files",
            "description": "Find files matching a glob pattern.",
            "parameters": {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string", "description": "Glob pattern (e.g. 'src/**/*.py')"},
                    "path": {"type": "string", "description": "Directory to search from (default: working directory)"},
                },
                "required": ["pattern"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "grep_files",
            "description": "Search file contents using a regex pattern.",
            "parameters": {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string", "description": "Regex pattern to search for"},
                    "include": {"type": "string", "description": "File glob pattern (e.g. '*.py')"},
                    "path": {"type": "string", "description": "Directory to search"},
                },
                "required": ["pattern"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "terminal_send",
            "description": "Send a command to a terminal session. The system automatically appends \\n. Do NOT include trailing \\n in your command.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "Command to execute"},
                    "terminal_id": {"type": "integer", "description": "Terminal ID (omit or 0 for primary)", "default": 0},
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "terminal_read",
            "description": "Read output from a terminal session (last 4096 bytes from circular buffer).",
            "parameters": {
                "type": "object",
                "properties": {
                    "terminal_id": {"type": "integer", "description": "Terminal ID", "default": 0},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "terminal_stop",
            "description": "Stop a running terminal session (SIGTERM, then SIGKILL after 3s).",
            "parameters": {
                "type": "object",
                "properties": {
                    "terminal_id": {"type": "integer", "description": "Terminal ID to stop", "default": 0},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "todo_create",
            "description": "Create a new todo list with optional initial items.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "List name"},
                    "items": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Initial todo items",
                    },
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "todo_check",
            "description": "Mark a todo item as completed.",
            "parameters": {
                "type": "object",
                "properties": {
                    "list_name": {"type": "string", "description": "Todo list name"},
                    "index": {"type": "integer", "description": "Index of the item to check (0-based)"},
                },
                "required": ["list_name", "index"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "plan_create",
            "description": "Create or update a plan document with structured markdown content.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Plan name"},
                    "content": {"type": "string", "description": "Plan content in markdown"},
                },
                "required": ["name", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "bit_checkpoint",
            "description": "Create a version checkpoint snapshot of all non-binary files in the working directory. Use before major refactors.",
            "parameters": {
                "type": "object",
                "properties": {
                    "description": {"type": "string", "description": "Description of this checkpoint"},
                },
                "required": ["description"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "bit_diff",
            "description": "Show unified diff between a checkpoint's file and the current file on disk.",
            "parameters": {
                "type": "object",
                "properties": {
                    "checkpoint_id": {"type": "integer", "description": "Checkpoint ID"},
                    "path": {"type": "string", "description": "File path to compare"},
                },
                "required": ["checkpoint_id", "path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "bit_restore",
            "description": "Restore working directory to a checkpoint's snapshot. Also truncates conversation to match.",
            "parameters": {
                "type": "object",
                "properties": {
                    "checkpoint_id": {"type": "integer", "description": "Checkpoint ID to restore"},
                },
                "required": ["checkpoint_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "bit_undo_file",
            "description": "Restore a single file from the most recent checkpoint that contains it.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File path to restore"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "spawn_subagent",
            "description": "Spawn a sub-agent to handle a complex isolated subtask. The sub-agent returns its final output.",
            "parameters": {
                "type": "object",
                "properties": {
                    "task": {"type": "string", "description": "Task description for the sub-agent"},
                },
                "required": ["task"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "skill_load",
            "description": "Load a skill file into the system prompt.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Skill name (without .md extension)"},
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "skill_unload",
            "description": "Unload a previously loaded skill from the system prompt.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Skill name"},
                },
                "required": ["name"],
            },
        },
    },
]


DESTRUCTIVE_TOOLS = {"write_file", "delete_file", "delete_dir"}
