# nlsh

Describe what you want to do in plain language; `nlsh` asks the DeepSeek API for
the matching shell command, shows it with a short explanation, and waits for your
confirmation before running it.

```
$ nlsh find the 5 largest files under this directory
╭─ proposed command ───────────────────────────────────────╮
│ $ du -ah . | sort -rh | head -n 5                         │
│                                                           │
│ Lists files by size and shows the five largest.          │
╰───────────────────────────────────────────────────────────╯
Run it? [y/n/e] (n):
```

`y` runs it, `n` cancels, `e` opens the command in your `$EDITOR` first.

## Install

One command sets up the virtual environment and all dependencies from the
lockfile:

```sh
uv sync
```

This creates `.venv/` and installs `nlsh`. Run it with `uv run nlsh ...`, or
activate the env first (`source .venv/bin/activate`) and just call `nlsh`.

Plain pip (no uv) works too:

```sh
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
pip install -e .
```

## Configure

Set your DeepSeek API key via environment variable:

```sh
export DEEPSEEK_API_KEY=sk-...
```

or create `~/.config/nlsh/config.toml`:

```toml
api_key  = "sk-..."
model    = "deepseek-v4-flash"        # optional (also: deepseek-v4-pro)
base_url = "https://api.deepseek.com" # optional
```

Resolution order for each setting is: environment variable → config file → default.

## Usage

```sh
nlsh <natural language request>

  -y, --yes       run without confirmation
  -n, --dry-run   only print the command, never run it
  --version       show version
```

## How it works

`nlsh` sends your request plus context (OS, shell, current directory) to the
DeepSeek chat API constrained to JSON output, parses `{command, explanation}`,
and runs the chosen command through your `$SHELL` so aliases and the working
directory behave as expected.
