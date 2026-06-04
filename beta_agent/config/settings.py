import json
import os
import shlex
from pathlib import Path
from typing import Optional

from beta_agent.providers.base import BaseProvider

DEFAULT_CONFIG = {
    "provider": "anthropic",
    "model": "claude-sonnet-4",
    "api_keys": {},
    "mode": "normal",
    "thinking_level": "medium",
    "max_subagents": 5,
    "max_tool_iterations": 50,
    "max_tokens": 0,
    "max_turn_time": 600,
    "stream_idle_timeout": 120,
}

BETA_AGENT_DIR = Path.home() / ".beta-agent"
CONFIG_PATH = BETA_AGENT_DIR / "config.json"
SESSIONS_DIR = BETA_AGENT_DIR / "sessions"
SKILLS_DIR = BETA_AGENT_DIR / "skills"


def ensure_dirs() -> None:
    BETA_AGENT_DIR.mkdir(parents=True, exist_ok=True)
    SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
    SKILLS_DIR.mkdir(parents=True, exist_ok=True)


def load_config() -> dict:
    ensure_dirs()
    if not CONFIG_PATH.exists():
        return DEFAULT_CONFIG.copy()
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        return {**DEFAULT_CONFIG, **data}
    except (json.JSONDecodeError, OSError):
        return DEFAULT_CONFIG.copy()


def save_config(config: dict) -> None:
    ensure_dirs()
    merged = {**DEFAULT_CONFIG, **config}
    tmp = CONFIG_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(merged, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(str(tmp), str(CONFIG_PATH))


def resolve_api_key(config: dict, provider_key: str) -> Optional[str]:
    env_var_map = {
        "anthropic": "ANTHROPIC_API_KEY",
        "openrouter": "OPENROUTER_API_KEY",
        "openai": "OPENAI_API_KEY",
        "gemini": "GEMINI_API_KEY",
        "custom": "CUSTOM_API_KEY",
    }
    if provider_key in config.get("api_keys", {}):
        key = config["api_keys"][provider_key]
        if key:
            return key
    env_var = env_var_map.get(provider_key)
    if env_var:
        env_val = os.environ.get(env_var)
        if env_val:
            return env_val
    return None


def get_provider(config: dict) -> BaseProvider:
    provider_key = config.get("provider", "anthropic")
    model = config.get("model", "claude-sonnet-4")
    api_key = resolve_api_key(config, provider_key)
    if not api_key:
        raise ValueError(
            f"API key for '{provider_key}' not found. "
            f"Set the appropriate environment variable or run /config to configure it."
        )
    from beta_agent.providers.anthropic import AnthropicProvider
    from beta_agent.providers.openrouter import OpenRouterProvider
    from beta_agent.providers.openai_provider import OpenAIProvider
    from beta_agent.providers.gemini import GeminiProvider
    from beta_agent.providers.custom import CustomProvider

    provider_map = {
        "anthropic": AnthropicProvider,
        "openrouter": OpenRouterProvider,
        "openai": OpenAIProvider,
        "gemini": GeminiProvider,
        "custom": CustomProvider,
    }
    provider_cls = provider_map.get(provider_key)
    if not provider_cls:
        raise ValueError(f"Unknown provider: {provider_key}")
    return provider_cls(api_key=api_key, model=model)


def install_skill(skill_path: Path) -> None:
    ensure_dirs()
    dest = SKILLS_DIR / skill_path.name
    content = skill_path.read_text(encoding="utf-8")
    dest.write_text(content, encoding="utf-8")


def list_available_skills() -> list[Path]:
    ensure_dirs()
    return sorted(SKILLS_DIR.glob("*.md"))


def get_skill_names() -> list[str]:
    return [p.stem for p in list_available_skills()]
