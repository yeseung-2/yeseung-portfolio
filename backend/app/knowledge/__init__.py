"""Knowledge package. Management models, import, and dry-run planning.

Live Neo4j writes, schema creation, and embedding generation are not part of
the import surface.
"""

from app.knowledge.models import SCHEMA_VERSION

__all__ = ["SCHEMA_VERSION"]
