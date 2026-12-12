"""Knowledge graph ingestion: validation, chunking, Neo4j load."""

from app.ingestion.validate import validate_document

__all__ = ["validate_document"]