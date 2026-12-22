"""Resolve project storage and settings without moving existing notebooks."""

import os
from pathlib import Path


def state_dir(project=Path(".")):
    """Keep old catalogs, notebook references and checkpoint paths together."""
    current = project / ".eql"
    legacy = project / ".discovery"
    if current.exists() or current.is_symlink() or not legacy.is_dir():
        return current
    return legacy


def setting(name, default=None):
    """An explicit EQL_ value, including an empty one, always takes precedence."""
    if name in os.environ:
        return os.environ[name]
    return os.environ.get("DISCOVERY_" + name.removeprefix("EQL_"), default)
