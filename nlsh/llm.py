"""DeepSeek client: natural language <-> shell command.

The DeepSeek API is OpenAI-compatible, so these are chat-completions calls
constrained to JSON output. Both a buffered and a streaming variant are
provided for the NL->command direction, plus a reverse "explain" call.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Tuple

import httpx

from .config import Config

SYSTEM_PROMPT = """\
You are nlsh, a tool that translates a user's natural language request into a \
single shell command for their terminal.

Rules:
- ALWAYS return exactly ONE concrete, runnable command. Never reply with a
  question and never refuse just because a detail (filename, path, pattern) is
  missing.
- When a value is unknown, fill in a clear placeholder the user can edit, such
  as path/to/folder, FILENAME, or "pattern". Do NOT use angle brackets <...> or
  other shell metacharacters in placeholders (they would break the shell). Say
  in the explanation what to replace.
- Map the intent faithfully: "强制"/"force" -> add -f; "递归"/"recursive" -> -r;
  and so on. Chain stages with pipes, && or ; when needed.
- Target the user's OS and shell given in the context.
- Prefer safe, idiomatic, widely-available commands. Do not invent flags.
- Do NOT wrap the command in markdown fences or backticks.
- Keep "explanation" to one short sentence in the user's language.
- If the command has multiple stages (joined by pipes |, && or ;), break it
  down: list each stage in "steps" with the exact segment and what it does.
  For a single simple command, return an empty "steps" array.
- Only set "command" to an empty string if the request genuinely cannot be a
  shell command at all (not merely under-specified); then explain why.

Respond ONLY with a JSON object of the form:
{
  "command": "<the command>",
  "explanation": "<one short sentence in the user's language>",
  "steps": [{"part": "<command segment>", "explain": "<what this stage does>"}]
}
"""

EXPLAIN_PROMPT = """\
You are nlsh. The user gives you an existing shell command; explain what it does.

Rules:
- Echo the command back unchanged in "command".
- "explanation": one short sentence summarising the overall effect, in the
  user's language (match the language of the request/comment if present, else
  default to Chinese).
- "steps": break the command into its stages (split on pipes |, && or ;, and
  group flags with their command). For each stage give the exact "part" and a
  short "explain" of what it does, including notable flags. For a trivial
  one-piece command you may still list a single step.
- Be accurate; do not invent flags that are not present.

Respond ONLY with a JSON object of the form:
{
  "command": "<the command, unchanged>",
  "explanation": "<one short sentence>",
  "steps": [{"part": "<segment>", "explain": "<what it does>"}]
}
"""


@dataclass
class Suggestion:
    command: str
    explanation: str
    steps: List[Tuple[str, str]] = field(default_factory=list)


class LLMError(RuntimeError):
    pass


def _user_message(query: str, os_name: str, shell: str, cwd: str) -> str:
    return (
        f"OS: {os_name}\n"
        f"Shell: {shell}\n"
        f"Current directory: {cwd}\n\n"
        f"Request: {query}"
    )


def _headers(cfg: Config) -> dict:
    return {
        "Authorization": f"Bearer {cfg.api_key}",
        "Content-Type": "application/json",
    }


def _payload(cfg: Config, system: str, user: str, *, stream: bool) -> dict:
    return {
        "model": cfg.model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": 0.0,
        "response_format": {"type": "json_object"},
        "stream": stream,
    }


def _suggestion_from_content(content: str) -> Suggestion:
    try:
        data = json.loads(content)
    except ValueError as exc:
        raise LLMError(f"Could not parse DeepSeek response: {exc}") from exc

    command = str(data.get("command", "")).strip()
    explanation = str(data.get("explanation", "")).strip()

    steps: List[Tuple[str, str]] = []
    raw_steps = data.get("steps")
    if isinstance(raw_steps, list):
        for item in raw_steps:
            if not isinstance(item, dict):
                continue
            part = str(item.get("part", "")).strip()
            explain = str(item.get("explain", "")).strip()
            if part:
                steps.append((part, explain))

    return Suggestion(command=command, explanation=explanation, steps=steps)


def _request_content(cfg: Config, system: str, user: str, timeout: float) -> str:
    """Buffered (non-streaming) chat-completions call returning message content."""
    if not cfg.has_key:
        raise LLMError("No API key configured.")
    try:
        resp = httpx.post(
            f"{cfg.base_url}/chat/completions",
            json=_payload(cfg, system, user, stream=False),
            headers=_headers(cfg),
            timeout=timeout,
        )
    except httpx.HTTPError as exc:
        raise LLMError(f"Request to DeepSeek failed: {exc}") from exc

    if resp.status_code != 200:
        detail = resp.text.strip()
        raise LLMError(f"DeepSeek returned HTTP {resp.status_code}: {detail[:300]}")

    try:
        return resp.json()["choices"][0]["message"]["content"]
    except (KeyError, IndexError, ValueError) as exc:
        raise LLMError(f"Could not parse DeepSeek response: {exc}") from exc


def suggest_command(
    query: str,
    cfg: Config,
    *,
    os_name: str,
    shell: str,
    cwd: str,
    timeout: float = 30.0,
) -> Suggestion:
    content = _request_content(
        cfg, SYSTEM_PROMPT, _user_message(query, os_name, shell, cwd), timeout
    )
    return _suggestion_from_content(content)


def explain_command(
    command: str,
    cfg: Config,
    *,
    os_name: str,
    shell: str,
    timeout: float = 30.0,
) -> Suggestion:
    """Reverse mode: given a shell command, describe what it does."""
    user = f"OS: {os_name}\nShell: {shell}\n\nCommand to explain:\n{command}"
    suggestion = _suggestion_from_content(
        _request_content(cfg, EXPLAIN_PROMPT, user, timeout)
    )
    # Always keep the user's original command, even if the model rephrased it.
    suggestion.command = command
    return suggestion


def extract_partial_command(buffer: str) -> str:
    """Best-effort extraction of the (possibly incomplete) "command" string value
    from a partial JSON buffer, for live display while streaming."""
    key = buffer.find('"command"')
    if key == -1:
        return ""
    colon = buffer.find(":", key + 9)
    if colon == -1:
        return ""
    quote = buffer.find('"', colon + 1)
    if quote == -1:
        return ""
    out: List[str] = []
    i = quote + 1
    n = len(buffer)
    while i < n:
        ch = buffer[i]
        if ch == "\\":
            if i + 1 >= n:
                break  # trailing escape, value not finished
            nxt = buffer[i + 1]
            out.append({"n": "\n", "t": "\t", '"': '"', "\\": "\\", "/": "/"}.get(nxt, nxt))
            i += 2
            continue
        if ch == '"':
            break  # closing quote -> value complete
        out.append(ch)
        i += 1
    return "".join(out)


def stream_command(
    query: str,
    cfg: Config,
    *,
    os_name: str,
    shell: str,
    cwd: str,
    on_delta: Optional[Callable[[str], None]] = None,
    timeout: float = 60.0,
) -> Suggestion:
    """Streaming NL->command call.

    `on_delta` is called with the full accumulated content so far each time a
    chunk arrives (use extract_partial_command to show the command live).
    Returns the parsed Suggestion once the stream completes.
    """
    if not cfg.has_key:
        raise LLMError("No API key configured.")

    content = ""
    try:
        with httpx.Client(timeout=timeout) as client:
            with client.stream(
                "POST",
                f"{cfg.base_url}/chat/completions",
                json=_payload(cfg, SYSTEM_PROMPT, _user_message(query, os_name, shell, cwd),
                              stream=True),
                headers=_headers(cfg),
            ) as resp:
                if resp.status_code != 200:
                    detail = resp.read().decode(errors="replace").strip()
                    raise LLMError(
                        f"DeepSeek returned HTTP {resp.status_code}: {detail[:300]}"
                    )
                for line in resp.iter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    data = line[len("data:"):].strip()
                    if data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                        delta = chunk["choices"][0]["delta"].get("content")
                    except (ValueError, KeyError, IndexError):
                        continue
                    if delta:
                        content += delta
                        if on_delta is not None:
                            on_delta(content)
    except httpx.HTTPError as exc:
        raise LLMError(f"Request to DeepSeek failed: {exc}") from exc

    return _suggestion_from_content(content)
