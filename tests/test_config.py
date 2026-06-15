"""Config resolution and persistence."""

import pytest

from nlsh import config as cfg


def _clear_env(monkeypatch):
    for var in (
        "DEEPSEEK_API_KEY",
        "NLSH_API_KEY",
        "DEEPSEEK_BASE_URL",
        "NLSH_MODEL",
    ):
        monkeypatch.delenv(var, raising=False)


def test_defaults_when_nothing_set(monkeypatch, tmp_path):
    _clear_env(monkeypatch)
    monkeypatch.setenv("NLSH_CONFIG", str(tmp_path / "missing.toml"))
    c = cfg.load_config()
    assert c.api_key is None
    assert c.has_key is False
    assert c.base_url == cfg.DEFAULT_BASE_URL
    assert c.model == cfg.DEFAULT_MODEL


def test_env_overrides_defaults(monkeypatch, tmp_path):
    _clear_env(monkeypatch)
    monkeypatch.setenv("NLSH_CONFIG", str(tmp_path / "missing.toml"))
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-env")
    monkeypatch.setenv("NLSH_MODEL", "model-env")
    c = cfg.load_config()
    assert c.api_key == "sk-env"
    assert c.has_key is True
    assert c.model == "model-env"


def test_base_url_trailing_slash_stripped(monkeypatch, tmp_path):
    _clear_env(monkeypatch)
    monkeypatch.setenv("NLSH_CONFIG", str(tmp_path / "missing.toml"))
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "https://example.com/")
    assert cfg.load_config().base_url == "https://example.com"


def test_toml_escape():
    assert cfg._toml_escape('a"b\\c') == 'a\\"b\\\\c'


@pytest.mark.skipif(cfg.tomllib is None, reason="tomllib unavailable (<3.11)")
def test_save_then_load_roundtrip(monkeypatch, tmp_path):
    _clear_env(monkeypatch)
    path = tmp_path / "config.toml"
    monkeypatch.setenv("NLSH_CONFIG", str(path))

    cfg.save_config({"api_key": "sk-file", "model": "model-file"})
    c = cfg.load_config()
    assert c.api_key == "sk-file"
    assert c.model == "model-file"

    # The key file is written with 0600 permissions.
    assert (path.stat().st_mode & 0o777) == 0o600


@pytest.mark.skipif(cfg.tomllib is None, reason="tomllib unavailable (<3.11)")
def test_save_merges_existing_keys(monkeypatch, tmp_path):
    _clear_env(monkeypatch)
    path = tmp_path / "config.toml"
    monkeypatch.setenv("NLSH_CONFIG", str(path))

    cfg.save_config({"api_key": "sk-keep"})
    cfg.save_config({"model": "model-new"})  # must not drop api_key
    c = cfg.load_config()
    assert c.api_key == "sk-keep"
    assert c.model == "model-new"


@pytest.mark.skipif(cfg.tomllib is None, reason="tomllib unavailable (<3.11)")
def test_env_wins_over_file(monkeypatch, tmp_path):
    _clear_env(monkeypatch)
    path = tmp_path / "config.toml"
    monkeypatch.setenv("NLSH_CONFIG", str(path))
    cfg.save_config({"api_key": "sk-file"})
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-env")
    assert cfg.load_config().api_key == "sk-env"
