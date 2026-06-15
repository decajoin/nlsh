"""DeepSeek client: turn a natural language request into a shell command.

The DeepSeek API is OpenAI-compatible, so this is a single chat-completions
call constrained to JSON output.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import List, Tuple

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


def suggest_command(
    query: str,
    cfg: Config,
    *,
    os_name: str,
    shell: str,
    cwd: str,
    timeout: float = 30.0,
) -> Suggestion:
    if not cfg.has_key:
        raise LLMError("No API key configured.")

    payload = {
        "model": cfg.model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": _user_message(query, os_name, shell, cwd)},
        ],
        "temperature": 0.0,
        "response_format": {"type": "json_object"},
        "stream": False,
    }
    headers = {
        "Authorization": f"Bearer {cfg.api_key}",
        "Content-Type": "application/json",
    }

    try:
        resp = httpx.post(
            f"{cfg.base_url}/chat/completions",
            json=payload,
            headers=headers,
            timeout=timeout,
        )
    except httpx.HTTPError as exc:
        raise LLMError(f"Request to DeepSeek failed: {exc}") from exc

    if resp.status_code != 200:
        detail = resp.text.strip()
        raise LLMError(f"DeepSeek returned HTTP {resp.status_code}: {detail[:300]}")

    try:
        content = resp.json()["choices"][0]["message"]["content"]
        data = json.loads(content)
    except (KeyError, IndexError, ValueError) as exc:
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
