"""Command-line interface for nlsh."""

from __future__ import annotations

import os
import platform
import subprocess
import sys
from typing import List, Optional

import typer
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Prompt
from rich.text import Text

from . import __version__
from .config import config_path, load_config
from .llm import LLMError, suggest_command

app = typer.Typer(
    add_completion=False,
    help="Describe what you want in natural language; nlsh proposes a shell "
    "command and asks before running it.",
)
console = Console()
err_console = Console(stderr=True)


def _detect_shell() -> str:
    shell = os.environ.get("SHELL", "")
    return os.path.basename(shell) if shell else "sh"


def _detect_os() -> str:
    system = platform.system()
    if system == "Linux":
        # Add distro hint when available for better command targeting.
        try:
            with open("/etc/os-release", encoding="utf-8") as fh:
                for line in fh:
                    if line.startswith("PRETTY_NAME="):
                        name = line.split("=", 1)[1].strip().strip('"')
                        return f"Linux ({name})"
        except OSError:
            pass
        return "Linux"
    if system == "Darwin":
        return f"macOS {platform.mac_ver()[0]}".strip()
    return system or "unknown"


def _version_callback(value: bool) -> None:
    if value:
        console.print(f"nlsh {__version__}")
        raise typer.Exit()


def _run_command(command: str, shell: str) -> int:
    """Run the command in the user's shell, inheriting the terminal."""
    shell_path = os.environ.get("SHELL") or "/bin/sh"
    try:
        completed = subprocess.run([shell_path, "-c", command])
        return completed.returncode
    except KeyboardInterrupt:
        return 130
    except OSError as exc:
        err_console.print(f"[red]Failed to run command:[/red] {exc}")
        return 1


@app.command()
def main(
    query: Optional[List[str]] = typer.Argument(
        None, help="Natural language description of what you want to do."
    ),
    yes: bool = typer.Option(
        False, "--yes", "-y", help="Run the suggested command without confirmation."
    ),
    dry_run: bool = typer.Option(
        False, "--dry-run", "-n", help="Only print the command; never run it."
    ),
    version: bool = typer.Option(
        False, "--version", callback=_version_callback, is_eager=True,
        help="Show version and exit."
    ),
) -> None:
    """Translate QUERY into a shell command and confirm before running."""
    if not query:
        err_console.print(
            "[yellow]Usage:[/yellow] nlsh <what you want to do>\n"
            "Example: nlsh find the 5 largest files under this directory"
        )
        raise typer.Exit(code=2)

    request = " ".join(query).strip()
    cfg = load_config()
    if not cfg.has_key:
        err_console.print(
            "[red]No DeepSeek API key found.[/red]\n"
            "Set one with:  [bold]export DEEPSEEK_API_KEY=sk-...[/bold]\n"
            f"or add  api_key = \"sk-...\"  to  {config_path()}"
        )
        raise typer.Exit(code=1)

    shell = _detect_shell()
    os_name = _detect_os()
    cwd = os.getcwd()

    try:
        with console.status("[dim]Asking DeepSeek…[/dim]", spinner="dots"):
            suggestion = suggest_command(
                request, cfg, os_name=os_name, shell=shell, cwd=cwd
            )
    except LLMError as exc:
        err_console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(code=1)

    if not suggestion.command:
        msg = suggestion.explanation or "No command could be generated for that request."
        err_console.print(f"[yellow]{msg}[/yellow]")
        raise typer.Exit(code=1)

    command = suggestion.command
    body = Text()
    body.append("$ ", style="dim")
    body.append(command, style="bold cyan")
    if suggestion.explanation:
        body.append("\n\n")
        body.append(suggestion.explanation, style="dim")
    console.print(Panel(body, title="proposed command", border_style="cyan", expand=False))

    if dry_run:
        return

    if yes:
        raise typer.Exit(code=_run_command(command, shell))

    choice = Prompt.ask(
        "[bold]Run it?[/bold]",
        choices=["y", "n", "e"],
        default="n",
        show_choices=True,
    )

    if choice == "n":
        console.print("[dim]Cancelled.[/dim]")
        raise typer.Exit(code=130)

    if choice == "e":
        try:
            command = typer.edit(command + "\n")
        except Exception:  # editor not available
            command = None
        if command is None:
            # Fall back to inline editing prompt.
            command = Prompt.ask("Edit command", default=suggestion.command)
        command = command.strip()
        if not command:
            console.print("[dim]Empty command, cancelled.[/dim]")
            raise typer.Exit(code=130)

    raise typer.Exit(code=_run_command(command, shell))


if __name__ == "__main__":  # pragma: no cover
    app()
