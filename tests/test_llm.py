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


def test_explain_keeps_original_command(monkeypatch):
    obj = {"command": "ls -la (rephrased)", "explanation": "lists files",
           "steps": [{"part": "ls", "explain": "list"}]}
    monkeypatch.setattr(llm.httpx, "post", lambda *a, **k: FakeResp(200, _wrap(obj)))
    s = llm.explain_command("ls -la", _cfg(), os_name="Linux", shell="bash")
    assert s.command == "ls -la"  # original is preserved, not the model's echo
    assert s.steps == [("ls", "list")]


# --- partial command extraction (for live streaming) ---------------------- #

def test_extract_partial_incomplete():
    buf = '{"command": "du -ah . | sort'
    assert llm.extract_partial_command(buf) == "du -ah . | sort"


def test_extract_partial_complete():
    buf = '{"command": "ls -la", "explanation": "x"}'
    assert llm.extract_partial_command(buf) == "ls -la"


def test_extract_partial_with_escapes():
    buf = '{"command": "echo \\"hi\\" && ls'
    assert llm.extract_partial_command(buf) == 'echo "hi" && ls'


def test_extract_partial_no_command_yet():
    assert llm.extract_partial_command('{"expl') == ""


# --- streaming parse ------------------------------------------------------ #

class _FakeStream:
    def __init__(self, lines, status=200):
        self.status_code = status
        self._lines = lines

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def iter_lines(self):
        yield from self._lines

    def read(self):
        return b""


class _FakeClient:
    def __init__(self, lines, status=200):
        self._lines = lines
        self._status = status

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def stream(self, *a, **k):
        return _FakeStream(self._lines, self._status)


def _sse_for(obj):
    text = json.dumps(obj)
    # split the content into a few streamed deltas
    pieces = [text[i:i + 8] for i in range(0, len(text), 8)]
    lines = [
        "data: " + json.dumps({"choices": [{"delta": {"content": p}}]})
        for p in pieces
    ]
    lines.append("data: [DONE]")
    return lines


def test_stream_command_parses_and_reports_deltas(monkeypatch):
    obj = {"command": "ls -la", "explanation": "list", "steps": []}
    monkeypatch.setattr(
        llm.httpx, "Client", lambda *a, **k: _FakeClient(_sse_for(obj))
    )
    seen = []
    s = llm.stream_command(
        "q", _cfg(), os_name="L", shell="sh", cwd="/",
        on_delta=lambda full: seen.append(llm.extract_partial_command(full)),
    )
    assert s.command == "ls -la"
    assert seen and seen[-1] == "ls -la"  # final delta shows the full command


def test_stream_command_http_error(monkeypatch):
    monkeypatch.setattr(
        llm.httpx, "Client", lambda *a, **k: _FakeClient([], status=401)
    )
    with pytest.raises(llm.LLMError):
        llm.stream_command("q", _cfg(), os_name="L", shell="sh", cwd="/")
