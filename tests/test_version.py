"""The package reports the version declared in pyproject.toml."""

import tomllib
from pathlib import Path

import texcheck


def test_version_is_the_one_in_pyproject():
    # Read, not pinned: every upgrade raises the patch version.
    pyproject = Path(__file__).resolve().parent.parent / "pyproject.toml"
    declared = tomllib.loads(pyproject.read_text())["project"]["version"]
    assert texcheck.__version__ == declared
