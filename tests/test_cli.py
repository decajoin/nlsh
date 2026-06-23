"""CLI flow and exit codes (network and execution stubbed)."""

from typer.testing import CliRunner

import nlsh.cli as cli
from nlsh.config import Config
from nlsh.llm import Suggestion

runner = CliRunner()


def _with_key(monkeypatch):
    monkeypatch.setattr(
        cli, "load_config",
        lambda: Config(api_key="sk", base_url="https://api.deepseek.com", model="m"),
    )


def _suggest(monkeypatch, suggestion):
    monkeypatch.setattr(cli, "suggest_command", lambda *a, **k: suggestion)


def _no_real_run(monkeypatch):
    monkeypatch.setattr(cli, "_run_command", lambda cmd: 0)


def test_no_query_exits_2():
    result = runner.invoke(cli.run_app, [])
    assert result.exit_code == 2


def test_missing_key_exits_1(monkeypatch):
    monkeypatch.setattr(
        cli, "load_config",
        lambda: Config(api_key=None, base_url="x", model="m"),
    )
    result = runner.invoke(cli.run_app, ["do", "something"])
    assert result.exit_code == 1


def test_dry_run_prints_and_exits_0(monkeypatch):
    _with_key(monkeypatch)
    _suggest(monkeypatch, Suggestion("ls -la", "list files", []))
    result = runner.invoke(cli.run_app, ["-n", "list", "files"])
    assert result.exit_code == 0
    assert "ls -la" in result.stdout


def test_cancel_exits_130(monkeypatch):
    _with_key(monkeypatch)
    _suggest(monkeypatch, Suggestion("ls", "list", []))
    result = runner.invoke(cli.run_app, ["list"], input="n\n")
    assert result.exit_code == 130


def test_confirm_runs_safe_command(monkeypatch):
    _with_key(monkeypatch)
    _suggest(monkeypatch, Suggestion("ls", "list", []))
    _no_real_run(monkeypatch)
    result = runner.invoke(cli.run_app, ["list"], input="y\n")
    assert result.exit_code == 0


def test_dangerous_wrong_confirmation_cancels(monkeypatch):
    _with_key(monkeypatch)
    _suggest(monkeypatch, Suggestion("rm -rf /tmp/x", "delete", []))
    _no_real_run(monkeypatch)
    result = runner.invoke(cli.run_app, ["delete"], input="y\nNO\n")
    assert result.exit_code == 130


def test_dangerous_full_yes_runs(monkeypatch):
    _with_key(monkeypatch)
    _suggest(monkeypatch, Suggestion("rm -rf /tmp/x", "delete", []))
    _no_real_run(monkeypatch)
    result = runner.invoke(cli.run_app, ["delete"], input="y\nyes\n")
    assert result.exit_code == 0


def test_yes_flag_still_gates_dangerous(monkeypatch):
    _with_key(monkeypatch)
    _suggest(monkeypatch, Suggestion("rm -rf /tmp/x", "delete", []))
    _no_real_run(monkeypatch)
    result = runner.invoke(cli.run_app, ["--yes", "delete"], input="NO\n")
    assert result.exit_code == 130


def test_edit_keeps_command_then_runs(monkeypatch):
    # Non-tty (CliRunner) -> edit falls back to a default-prefilled prompt;
    # an empty line keeps the command, then "y" runs it.
    _with_key(monkeypatch)
    _suggest(monkeypatch, Suggestion("ls", "list", []))
    _no_real_run(monkeypatch)
    result = runner.invoke(cli.run_app, ["list"], input="e\n\ny\n")
    assert result.exit_code == 0


def test_edit_to_empty_cancels(monkeypatch):
    _with_key(monkeypatch)
    _suggest(monkeypatch, Suggestion("ls", "list", []))
    monkeypatch.setattr(cli, "_edit_command", lambda command: "")
    result = runner.invoke(cli.run_app, ["list"], input="e\n")
    assert result.exit_code == 130


def test_empty_command_exits_1(monkeypatch):
    _with_key(monkeypatch)
    _suggest(monkeypatch, Suggestion("", "not a shell task", []))
    result = runner.invoke(cli.run_app, ["-n", "write a poem"])
    assert result.exit_code == 1


def test_copy_choice_copies_and_exits_0(monkeypatch):
    _with_key(monkeypatch)
    _suggest(monkeypatch, Suggestion("ls -la", "list", []))
    monkeypatch.setattr(cli, "_run_command", lambda cmd: 0)
    copied = {}
    monkeypatch.setattr(cli, "_copy_to_clipboard",
                        lambda text: copied.setdefault("text", text) or "test")
    result = runner.invoke(cli.run_app, ["list"], input="c\n")
    assert result.exit_code == 0
    assert copied["text"] == "ls -la"


def test_copy_prefers_osc52_on_tty(monkeypatch):
    import base64

    written = []

    class FakeOut:
        def isatty(self):
            return True

        def write(self, s):
            written.append(s)

        def flush(self):
            pass

    monkeypatch.setattr(cli.sys, "stdout", FakeOut())
    method = cli._copy_to_clipboard("ls -la")
    assert method == "osc52"
    out = "".join(written)
    assert "\033]52;c;" in out
    assert base64.b64encode(b"ls -la").decode() in out


def test_copy_falls_back_to_tool_without_tty(monkeypatch):
    class FakeOut:
        def isatty(self):
            return False

    monkeypatch.setattr(cli.sys, "stdout", FakeOut())
    monkeypatch.setattr(
        cli.shutil, "which",
        lambda name: "/usr/bin/" + name if name == "xclip" else None,
    )
    seen = {}
    monkeypatch.setattr(
        cli.subprocess, "run",
        lambda argv, **k: seen.setdefault("argv", argv),
    )
    method = cli._copy_to_clipboard("ls")
    assert method == "xclip"
    assert seen["argv"][0] == "xclip"


def test_explain_renders_and_exits_0(monkeypatch):
    monkeypatch.setattr(
        cli, "load_config",
        lambda: Config(api_key="sk", base_url="x", model="m"),
    )
    monkeypatch.setattr(
        cli, "explain_command",
        lambda *a, **k: Suggestion("git log --oneline", "shows compact history",
                                   [("git log", "history"), ("--oneline", "compact")]),
    )
    result = runner.invoke(cli.explain_app, ["git", "log", "--oneline"])
    assert result.exit_code == 0
    assert "git log --oneline" in result.stdout


def test_explain_missing_key_exits_1(monkeypatch):
    monkeypatch.setattr(
        cli, "load_config",
        lambda: Config(api_key=None, base_url="x", model="m"),
    )
    result = runner.invoke(cli.explain_app, ["ls"])
    assert result.exit_code == 1


# --- argv routing (config/explain vs. natural-language query) ------------- #

def _route(monkeypatch, argv):
    """Run cli.app() with a fake argv and report which sub-app it dispatched to."""
    routed = {}
    monkeypatch.setattr(cli.sys, "argv", ["nlsh", *argv])
    monkeypatch.setattr(cli, "config_app", lambda **k: routed.update(to="config", **k))
    monkeypatch.setattr(cli, "explain_app", lambda **k: routed.update(to="explain", **k))
    monkeypatch.setattr(cli, "run_app", lambda **k: routed.update(to="run", **k))
    cli.app()
    return routed


def test_route_config_subcommand(monkeypatch):
    routed = _route(monkeypatch, ["config", "show"])
    assert routed["to"] == "config"
    assert routed["args"] == ["show"]


def test_route_config_bare_shows_help(monkeypatch):
    assert _route(monkeypatch, ["config"])["to"] == "config"


def test_route_config_natural_language_is_a_query(monkeypatch):
    routed = _route(monkeypatch, ["config", "the", "nginx", "proxy"])
    assert routed["to"] == "run"
    assert routed["args"] == ["config", "the", "nginx", "proxy"]


def test_route_explain_subcommand(monkeypatch):
    routed = _route(monkeypatch, ["explain", "git", "log"])
    assert routed["to"] == "explain"
    assert routed["args"] == ["git", "log"]


def test_route_dashdash_forces_query(monkeypatch):
    routed = _route(monkeypatch, ["--", "explain", "why", "my", "disk", "is", "full"])
    assert routed["to"] == "run"
    assert routed["args"] == ["explain", "why", "my", "disk", "is", "full"]


def test_route_plain_query(monkeypatch):
    routed = _route(monkeypatch, ["find", "large", "files"])
    assert routed["to"] == "run"
    assert routed["args"] == ["find", "large", "files"]
