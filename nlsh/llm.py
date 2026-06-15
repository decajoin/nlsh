"""DeepSeek client: turn a natural language request into a shell command.

The DeepSeek API is OpenAI-compatible, so this is a single chat-completions
call constrained to JSON output.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

import httpx

from .config import Config

SYSTEM_PROMPT = """\
You are nlsh, a tool that translates a user's natural language request into a \
single shell command for their terminal.

Rules:
- Return exactly ONE command line. Chain steps with && or pipes if needed.
- Target the user's OS and shell given in the context.
- Prefer safe, idiomatic, widely-available commands. Do not invent flags.
- Do NOT wrap the command in markdown fences or backticks.
- If the request is impossible or unsafe to express as one command, set
  "command" to an empty string and explain why.

Respond ONLY with a JSON object of the form:
{"command": "<the command>", "explanation": "<one short sentence in the user's language>"}
"""


@dataclass
class Suggestion:
    command: str
    explanation: str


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
    return Suggestion(command=command, explanation=explanation)
