"""Data directory resolution for editable and installed packages."""
import runpy
from pathlib import Path

import pulso.config as config


def test_repository_default(monkeypatch, tmp_path):
    monkeypatch.delenv("PULSO_DATA_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    values = runpy.run_path(config.__file__)
    assert values["DATA_DIR"] == Path(config.__file__).resolve().parents[2] / "data"


def test_env_priority(monkeypatch, tmp_path):
    monkeypatch.setenv("PULSO_DATA_DIR", str(tmp_path / "custom"))
    values = runpy.run_path(config.__file__)
    assert values["DATA_DIR"] == tmp_path / "custom"
    assert values["OUTPUTS_DIR"] == tmp_path / "custom" / "outputs"


def test_installed_package_uses_cwd_repository(monkeypatch, tmp_path):
    installed = tmp_path / "site-packages" / "pulso"
    installed.mkdir(parents=True)
    source = installed / "config.py"
    source.write_text(Path(config.__file__).read_text(encoding="utf-8"), encoding="utf-8")
    repo = tmp_path / "repo"
    nested = repo / "nested"
    nested.mkdir(parents=True)
    (repo / "pyproject.toml").touch()
    monkeypatch.chdir(nested)
    monkeypatch.delenv("PULSO_DATA_DIR", raising=False)
    assert runpy.run_path(str(source))["DATA_DIR"] == repo / "data"
