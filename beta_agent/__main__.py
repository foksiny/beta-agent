import asyncio
from pathlib import Path
from typing import Optional

import typer

app = typer.Typer(add_completion=False)


@app.command()
def _main(
    dir: Optional[Path] = typer.Option(None, "--dir", "-d",
        help="Working directory"),
    yolo: bool = typer.Option(False, "--yolo",
        help="Start in YOLO mode"),
    session: Optional[str] = typer.Option(None, "--session", "-s",
        help="Session ID to load"),
    provider: Optional[str] = typer.Option(None, "--provider",
        help="Override provider"),
    model: Optional[str] = typer.Option(None, "--model",
        help="Override model"),
    add_skill: Optional[Path] = typer.Option(None, "--add-skill", "-as",
        help="Add a skill file and exit"),
) -> None:
    from beta_agent.cli.app import BetaAgentApp
    from beta_agent.config.settings import install_skill, BETA_AGENT_DIR

    BETA_AGENT_DIR.mkdir(parents=True, exist_ok=True)

    if add_skill:
        if not add_skill.exists():
            typer.echo(f"Error: File not found: {add_skill}", err=True)
            raise typer.Exit(1)
        install_skill(add_skill)
        typer.echo(f"Skill installed from {add_skill}")
        return

    work_dir = dir or Path.cwd()
    work_dir = work_dir.resolve()

    asyncio.run(BetaAgentApp(
        work_dir=work_dir,
        yolo=yolo,
        session_id=session,
        provider_override=provider,
        model_override=model,
    ).run())


def cli() -> None:
    app()


if __name__ == "__main__":
    cli()
