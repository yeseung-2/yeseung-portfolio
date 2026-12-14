"""Errors for the knowledge-management layer.

Apply and restore stay disabled unless a caller passes the explicit
confirmation flags. This phase does not enable live Neo4j writes.
"""

from __future__ import annotations


class KnowledgeMigrationError(RuntimeError):
    """Base error. Messages are stable codes, not document text."""


class MigrationApplyDisabled(KnowledgeMigrationError):
    """A write, backup overwrite, or restore was requested without authorization."""


class ReadOnlyQueryError(KnowledgeMigrationError):
    """A query is not a single read-only statement."""
