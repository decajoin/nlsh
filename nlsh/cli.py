"""Command-line interface for nlsh."""

from __future__ import annotations

import base64
import os
import platform
import re
import shutil
import subprocess
import sys
from typing import List, Optional

import typer
from rich.console import Console
from rich.live import Live
from rich.panel import Panel
from rich.prompt import Prompt
from rich.text import Text

from . import __version__
from .config import (
    PRO_MODEL,
    config_path,
    load_config,
    save_config,
)
from .llm import (
    LLMError,
    Suggestion,
    explain_command,
    extract_partial_command,
    stream_command,
    suggest_command,
)

run_app = typer.Typer(
    add_completion=False,
    help="Describe what you want in natural language; nlsh proposes a shell "
    "command and asks before running it. Run `nlsh config set-key` to store "
    "your API key.",
)
config_app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="Manage nlsh configuration (~/.config/nlsh/config.toml).",
)
explain_app = typer.Typer(add_completion=False)

console = Console()
err_console = Console(stderr=True)


# --------------------------------------------------------------------------- #
# Clipboard
# --------------------------------------------------------------------------- #
def _copy_to_clipboard(text: str) -> str:
    """Copy `text` to the clipboard. Returns the method used, or "" on failure.

    Prefers an OSC 52 terminal escape: it routes through the terminal to the
    *local* clipboard, which is what you want over SSH (local tools like pbcopy
    or xclip would only touch the remote machine's clipboard). Falls back to
    local clipboard tools when there is no terminal.
    """
    if sys.stdout.isatty():
        try:
            b64 = base64.b64encode(text.encode()).decode()
            sys.stdout.write(f"\033]52;c;{b64}\a")
            sys.stdout.flush()
            return "osc52"
        except Exception:
            pass
    tools = [
        (["pbcopy"], "pbcopy"),
        (["wl-copy"], "wl-copy"),
        (["xclip", "-selection", "clipboard"], "xclip"),
        (["xsel", "--clipboard", "--input"], "xsel"),
        (["clip.exe"], "clip"),
    ]
    for argv, name in tools:
        if shutil.which(argv[0]):
            try:
                subprocess.run(argv, input=text.encode(), check=True)
                return name
            except (OSError, subprocess.CalledProcessError):
                continue
    return ""


# --------------------------------------------------------------------------- #
# Dangerous-command detection
# --------------------------------------------------------------------------- #
# Each entry: (compiled pattern, human-readable reason). A match means the
# command needs an explicit typed "yes" before it runs.
_RISK_PATTERNS = [
    (re.compile(r"\brm\s+-\w*[rf]\w*\s+(/|/\*|~|\$HOME)(\s|/|$)"),
     "递归删除根目录或家目录 (rm -rf /)"),
    (re.compile(r"\brm\s+-\w*[rf]"),
     "强制/递归删除文件，可能不可恢复 (rm -rf)"),
    (re.compile(r"\bdd\b[^|;&]*\bof=/dev/"),
     "用 dd 直接写入磁盘设备，会覆盖数据"),
    (re.compile(r"\bmkfs\b"),
     "格式化文件系统 (mkfs)，会清空目标"),
    (re.compile(r">\s*/dev/(sd|nvme|hd|vd|disk|mmcblk)"),
     "重定向写入块设备，会破坏磁盘"),
    (re.compile(r":\s*\(\s*\)\s*\{"),
     "疑似 fork 炸弹，会耗尽系统资源"),
    (re.compile(r"\bchmod\s+-R\b"),
     "递归修改权限 (chmod -R)，影响面大"),
    (re.compile(r"\bchown\s+-R\b"),
     "递归修改属主 (chown -R)，影响面大"),
    (re.compile(r"\b(curl|wget)\b[^|]*\|\s*(sudo\s+)?(ba)?sh\b"),
     "下载脚本直接执行 (curl | sh)，来源不可信"),
    (re.compile(r"\b(shutdown|reboot|halt|poweroff)\b|\binit\s+0\b"),
     "关机/重启系统"),
    (re.compile(r"\bsudo\b"),
     "以 root 权限执行"),
]


def risk_check(command: str) -> List[str]:
    """Return a list of reasons the command looks dangerous (empty if safe)."""
    return [reason for pattern, reason in _RISK_PATTERNS if pattern.search(command)]


# --------------------------------------------------------------------------- #
# Environment detection
# --------------------------------------------------------------------------- #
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


def _run_command(command: str) -> int:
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


# --------------------------------------------------------------------------- #
# Rendering
# --------------------------------------------------------------------------- #
def _render_suggestion(suggestion: Suggestion, command: str) -> None:
    body = Text()
    body.append("$ ", style="dim")
    body.append(command, style="bold cyan")
    if suggestion.explanation:
        body.append("\n\n")
        body.append(suggestion.explanation, style="dim")
    console.print(
        Panel(body, title="proposed command", border_style="cyan", expand=False)
    )

    if len(suggestion.steps) > 1:
        steps = Text()
        for i, (part, explain) in enumerate(suggestion.steps, 1):
            steps.append(f"{i}. ", style="bold")
            steps.append(part, style="cyan")
            if explain:
                steps.append(f"\n   {explain}", style="dim")
            if i < len(suggestion.steps):
                steps.append("\n")
        console.print(Panel(steps, title="步骤分解", border_style="dim", expand=False))


def _render_risks(risks: List[str]) -> None:
    warn = Text()
    warn.append("⚠ 危险操作检测\n", style="bold red")
    for reason in risks:
        warn.append(f"  • {reason}\n", style="red")
    console.print(Panel(warn, border_style="red", expand=False))


def _stream_with_live(request, cfg, os_name, shell, cwd) -> Suggestion:
    """Stream the command, showing it type out live, then return the Suggestion.

    The live preview is transient: once the stream completes the caller renders
    the final panel (with explanation and step breakdown) in its place.
    """
    def panel_for(partial: str) -> Panel:
        body = Text()
        body.append("$ ", style="dim")
        body.append(partial or "…", style="bold cyan")
        return Panel(
            body, title=f"streaming ({cfg.model})", border_style="cyan", expand=False
        )

    with Live(panel_for(""), console=console, transient=True, refresh_per_second=20) as live:
        def on_delta(content: str) -> None:
            live.update(panel_for(extract_partial_command(content)))

        return stream_command(
            request, cfg, os_name=os_name, shell=shell, cwd=cwd, on_delta=on_delta
        )


def _edit_command(command: str) -> str:
    """Let the user edit `command` on a line pre-filled with the current text.

    Uses prompt_toolkit so the command sits in the editable buffer (cursor at the
    end) regardless of the readline backend — `readline`'s startup hook is a no-op
    under the libedit build that ships with many Pythons. Falls back to a plain
    prompt when prompt_toolkit is unavailable or stdin is not a terminal.
    """
    if sys.stdin.isatty():
        try:
            from prompt_toolkit import prompt as ptk_prompt

            return ptk_prompt("$ ", default=command).strip()
        except Exception:
            pass
    return Prompt.ask("Edit command", default=command).strip()


def _confirm_dangerous() -> bool:
    """Require the user to type the full word 'yes'."""
    typed = Prompt.ask(
        "[bold red]此命令被标记为危险，输入完整的 'yes' 才执行[/bold red]",
        default="",
        show_default=False,
    )
    return typed.strip() == "yes"


# --------------------------------------------------------------------------- #
# Main run command (default, no subcommand name)
# --------------------------------------------------------------------------- #
@run_app.command()
def run(
    query: Optional[List[str]] = typer.Argument(
        None, help="Natural language description of what you want to do."
    ),
    pro: bool = typer.Option(
        False, "--pro", help=f"Use the stronger model ({PRO_MODEL}) for this request."
    ),
    model: Optional[str] = typer.Option(
        None, "--model", "-m", help="Override the model id for this request."
    ),
    yes: bool = typer.Option(
        False, "--yes", "-y", help="Run without confirmation (dangerous commands still prompt)."
    ),
    dry_run: bool = typer.Option(
        False, "--dry-run", "-n", help="Only print the command; never run it."
    ),
    no_stream: bool = typer.Option(
        False, "--no-stream", help="Disable streaming; wait for the full response."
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
            "Example: nlsh find the 5 largest files under this directory\n"
            "First time? Run:  nlsh config set-key"
        )
        raise typer.Exit(code=2)

    request = " ".join(query).strip()
    cfg = load_config()
    if not cfg.has_key:
        err_console.print(
            "[red]No DeepSeek API key found.[/red]\n"
            "Set one with:  [bold]nlsh config set-key[/bold]\n"
            "or:           [bold]export DEEPSEEK_API_KEY=sk-...[/bold]"
        )
        raise typer.Exit(code=1)

    # Model override precedence: --model > --pro > configured default.
    if model:
        cfg.model = model
    elif pro:
        cfg.model = PRO_MODEL

    shell = _detect_shell()
    os_name = _detect_os()
    cwd = os.getcwd()

    use_stream = not no_stream and sys.stdout.isatty()
    try:
        if use_stream:
            suggestion = _stream_with_live(request, cfg, os_name, shell, cwd)
        else:
            with console.status(
                f"[dim]Asking DeepSeek ({cfg.model})…[/dim]", spinner="dots"
            ):
                suggestion = suggest_command(
                    request, cfg, os_name=os_name, shell=shell, cwd=cwd
                )
    except LLMError as exc:
        err_console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(code=1)

    if not suggestion.command:
        msg = suggestion.explanation or "无法为该请求生成命令。"
        console.print(
            Panel(Text(msg, style="yellow"), title="no command",
                  border_style="yellow", expand=False)
        )
        raise typer.Exit(code=1)

    command = suggestion.command
    _render_suggestion(suggestion, command)

    if dry_run:
        return

    # --yes auto-runs only safe commands; dangerous ones still require a typed yes.
    if yes:
        risks = risk_check(command)
        if risks:
            _render_risks(risks)
            if not _confirm_dangerous():
                console.print("[dim]Cancelled.[/dim]")
                raise typer.Exit(code=130)
        raise typer.Exit(code=_run_command(command))

    # Interactive confirm loop (re-checks risk after an edit).
    while True:
        risks = risk_check(command)
        if risks:
            _render_risks(risks)

        choice = Prompt.ask(
            "[bold]Run it?[/bold] [dim](y run / n cancel / e edit / c copy)[/dim]",
            choices=["y", "n", "e", "c"],
            default="n",
            show_choices=False,
        )

        if choice == "n":
            console.print("[dim]Cancelled.[/dim]")
            raise typer.Exit(code=130)

        if choice == "c":
            method = _copy_to_clipboard(command)
            if method:
                console.print(f"[green]Copied to clipboard[/green] [dim]({method})[/dim]")
            else:
                console.print(
                    "[yellow]No clipboard tool found.[/yellow] Copy it manually:\n"
                    f"  {command}"
                )
            raise typer.Exit(code=0)

        if choice == "e":
            command = _edit_command(command)
            if not command:
                console.print("[dim]Empty command, cancelled.[/dim]")
                raise typer.Exit(code=130)
            continue  # re-loop: re-check risk and re-prompt on the edited command

        # choice == "y"
        if risks and not _confirm_dangerous():
            console.print("[dim]Cancelled.[/dim]")
            raise typer.Exit(code=130)
        break

    raise typer.Exit(code=_run_command(command))


# --------------------------------------------------------------------------- #
# `nlsh config ...` subcommands
# --------------------------------------------------------------------------- #
@config_app.command("set-key")
def config_set_key(
    model: Optional[str] = typer.Option(
        None, "--model", "-m", help="Also set the default model."
    ),
) -> None:
    """Store your DeepSeek API key in the config file (mode 0600)."""
    key = Prompt.ask("DeepSeek API key", password=True)
    key = (key or "").strip()
    if not key:
        err_console.print("[yellow]No key entered, nothing changed.[/yellow]")
        raise typer.Exit(code=1)
    path = save_config({"api_key": key, "model": model})
    console.print(f"[green]Saved[/green] to {path}")


@config_app.command("set-model")
def config_set_model(
    model: str = typer.Argument(..., help="Model id, e.g. deepseek-v4-pro."),
) -> None:
    """Set the default model in the config file."""
    path = save_config({"model": model})
    console.print(f"[green]Saved[/green] model = {model}  ({path})")


@config_app.command("show")
def config_show() -> None:
    """Show the resolved configuration (the API key is masked)."""
    cfg = load_config()
    masked = "—"
    if cfg.api_key:
        k = cfg.api_key
        masked = f"{k[:4]}…{k[-4:]}" if len(k) > 8 else "set"
    console.print(f"config file : {config_path()}")
    console.print(f"api_key     : {masked}")
    console.print(f"base_url    : {cfg.base_url}")
    console.print(f"model       : {cfg.model}")


# --------------------------------------------------------------------------- #
# `nlsh explain <command>` — reverse mode
# --------------------------------------------------------------------------- #
@explain_app.command(context_settings={"ignore_unknown_options": True})
def explain(
    command: List[str] = typer.Argument(
        ..., help="The shell command to explain (quote it or just paste it)."
    ),
) -> None:
    """Explain what an existing shell command does, stage by stage."""
    text = " ".join(command).strip()
    if not text:
        err_console.print("[yellow]Usage:[/yellow] nlsh explain <command>")
        raise typer.Exit(code=2)

    cfg = load_config()
    if not cfg.has_key:
        err_console.print(
            "[red]No DeepSeek API key found.[/red] Run [bold]nlsh config set-key[/bold]."
        )
        raise typer.Exit(code=1)

    try:
        with console.status("[dim]Asking DeepSeek…[/dim]", spinner="dots"):
            suggestion = explain_command(
                text, cfg, os_name=_detect_os(), shell=_detect_shell()
            )
    except LLMError as exc:
        err_console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(code=1)

    _render_suggestion(suggestion, suggestion.command)


# --------------------------------------------------------------------------- #
# Entry point: route `nlsh config`/`nlsh explain` to their apps, else run.
# --------------------------------------------------------------------------- #
# The config subcommands form a closed set, so we can tell "nlsh config show"
# (a subcommand) apart from "nlsh config the nginx proxy" (a request that just
# happens to start with the word "config").
_CONFIG_SUBCOMMANDS = {"set-key", "set-model", "show"}
_HELP_FLAGS = {"-h", "--help"}


def app() -> None:
    argv = sys.argv[1:]

    # An explicit "--" forces the default (translate) command, so a natural
    # language request that starts with a reserved word isn't mistaken for a
    # subcommand:  nlsh -- explain why my disk is full
    if argv and argv[0] == "--":
        run_app(args=argv[1:], prog_name="nlsh")
        return

    # "config" routes to the config subcommands only when it is actually followed
    # by one (or by a help flag, or nothing); otherwise it is a request to translate.
    if argv and argv[0] == "config" and (
        len(argv) == 1 or argv[1] in _CONFIG_SUBCOMMANDS or argv[1] in _HELP_FLAGS
    ):
        config_app(args=argv[1:], prog_name="nlsh config")
    elif argv and argv[0] == "explain":
        explain_app(args=argv[1:], prog_name="nlsh explain")
    else:
        run_app(args=argv, prog_name="nlsh")


if __name__ == "__main__":  # pragma: no cover
    app()
