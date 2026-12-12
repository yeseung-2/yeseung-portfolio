"""Obsidian Vault → rag_candidate.json export (design + stubs)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class ObsidianExportConfig:
    vault_root: Path
    publication_policy_path: Path | None = None
    stable_id_registry_path: Path | None = None


def export_vault_to_rag_json(config: ObsidianExportConfig) -> dict[str, Any]:
    raise NotImplementedError(
        "Obsidian export pending user vault schema confirmation."
    )
