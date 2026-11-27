"""Reads the TOML files in the config folder."""

import tomllib
from pathlib import Path
from typing import Any

CONFIG_DIR = Path(__file__).parent / "config"


def load(name: str) -> dict[str, Any]:
    """Returns the contents of config/<name>.toml, for example load("retrieval")."""
    with (CONFIG_DIR / f"{name}.toml").open("rb") as file:
        return tomllib.load(file)
