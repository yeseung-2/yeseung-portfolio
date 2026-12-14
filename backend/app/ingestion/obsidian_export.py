"""Obsidian export adapter for the existing sync CLI.

The historical stub raised NotImplementedError. This module parses a vault
through the management importer. It does not write a JSON file unless
export_path is set, and that file omits private and display-only bodies.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.knowledge.importer import baseline_rag_payload, import_vault, summarize_import


@dataclass
class ObsidianExportConfig:
    vault_root: Path
    publication_policy_path: Path | None = None
    stable_id_registry_path: Path | None = None
    export_path: Path | None = None


def export_vault_to_rag_json(config: ObsidianExportConfig) -> dict[str, Any]:
    result = import_vault(config.vault_root)
    summary = summarize_import(result)
    summary["stable_id_registry_used"] = False
    summary["export_written"] = False
    if config.stable_id_registry_path is not None:
        summary["stable_id_registry_ignored"] = True
    if config.export_path is not None:
        payload = baseline_rag_payload(result)
        config.export_path.parent.mkdir(parents=True, exist_ok=True)
        config.export_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        summary["export_written"] = True
        summary["exported_note_count"] = len(payload["notes"])
        summary["exported_relation_count"] = len(payload["relations"])
    if config.publication_policy_path is not None:
        summary["publication_policy_path_received"] = True
    return summary
