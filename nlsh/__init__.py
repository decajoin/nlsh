"""nlsh — natural language to shell command CLI."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("nlsh-cli")  # PyPI distribution name (command is `nlsh`)
except PackageNotFoundError:  # not installed (e.g. running from a source tree)
    __version__ = "0+unknown"
