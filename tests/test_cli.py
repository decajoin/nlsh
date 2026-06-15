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
