"""DeepSeek response parsing (HTTP layer stubbed)."""

import json

import pytest

import nlsh.llm as llm
from nlsh.config import Config


class FakeResp:
    def __init__(self, status, payload):
        self.status_code = status
        self._payload = payload
        self.text = json.dumps(payload)

    def json(self):
        return self._payload


def _cfg(api_key="sk-test"):
    return Config(api_key=api_key, base_url="https://api.deepseek.com", model="m")


def _wrap(obj):
    return {"choices": [{"message": {"content": json.dumps(obj)}}]}


def _call(monkeypatch, status, payload):
    monkeypatch.setattr(llm.httpx, "post", lambda *a, **k: FakeResp(status, payload))
    return llm.suggest_command(
        "q", _cfg(), os_name="Linux", shell="bash", cwd="/tmp"
    )


def test_parses_command_explanation_and_steps(monkeypatch):
    obj = {
        "command": "du -ah . | sort -rh | head -n 5",
        "explanation": "largest files",
        "steps": [
            {"part": "du -ah .", "explain": "list sizes"},
            {"part": "sort -rh", "explain": "sort desc"},
        ],
    }
    s = _call(monkeypatch, 200, _wrap(obj))
    assert s.command == "du -ah . | sort -rh | head -n 5"
    assert s.explanation == "largest files"
    assert s.steps == [("du -ah .", "list sizes"), ("sort -rh", "sort desc")]


def test_missing_steps_defaults_to_empty(monkeypatch):
    s = _call(monkeypatch, 200, _wrap({"command": "ls", "explanation": "x"}))
    assert s.command == "ls"
    assert s.steps == []


def test_empty_command_is_allowed(monkeypatch):
    s = _call(monkeypatch, 200, _wrap({"command": "", "explanation": "nope"}))
    assert s.command == ""
    assert s.explanation == "nope"


def test_no_api_key_raises():
    with pytest.raises(llm.LLMError):
        llm.suggest_command(
            "q", _cfg(api_key=None), os_name="L", shell="sh", cwd="/"
        )


def test_non_200_raises(monkeypatch):
    with pytest.raises(llm.LLMError):
        _call(monkeypatch, 401, {"error": "unauthorized"})


def test_unparseable_content_raises(monkeypatch):
    payload = {"choices": [{"message": {"content": "this is not json"}}]}
    with pytest.raises(llm.LLMError):
        _call(monkeypatch, 200, payload)


def test_network_error_raises(monkeypatch):
    def boom(*a, **k):
        raise llm.httpx.ConnectError("down")

    monkeypatch.setattr(llm.httpx, "post", boom)
    with pytest.raises(llm.LLMError):
        llm.suggest_command("q", _cfg(), os_name="L", shell="sh", cwd="/")
