"""Private file permissions for migration artifacts.

Evaluation snapshots are not rewritten. Callers that replace file contents
must refuse snapshot names before writing.
"""

from __future__ import annotations

import os
from pathlib import Path

PRIVATE_DIR_MODE = 0o700
PRIVATE_FILE_MODE = 0o600


def restrict_private_tree(directory: Path) -> None:
    """Tighten a migration directory and the files already inside it."""
    directory.mkdir(parents=True, exist_ok=True)
    os.chmod(directory, PRIVATE_DIR_MODE)
    for path in directory.iterdir():
        if path.is_file():
            os.chmod(path, PRIVATE_FILE_MODE)
        elif path.is_dir():
            restrict_private_tree(path)


def write_private_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, PRIVATE_DIR_MODE)
    path.write_text(text, encoding="utf-8")
    os.chmod(path, PRIVATE_FILE_MODE)
