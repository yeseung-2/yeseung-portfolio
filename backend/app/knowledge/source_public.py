"""Portfolio projects and read-only views of the published state.

Mixed into ``MemorySourceRepository``; methods read its state through ``self``.
"""

from __future__ import annotations

from typing import Any

from app.knowledge.models import DocumentRelation, KnowledgeDocument
from app.knowledge.review_service import ReviewProgressEntry
from app.knowledge.source_common import _SLUG, SourceStorageError, PortfolioRecord


class PublicReadMixin:
    def save_project(self, fields: dict[str, Any]) -> PortfolioRecord:
        slug = str(fields.get("slug") or "")
        if not _SLUG.match(slug):
            raise SourceStorageError("invalid_project_slug")
        image = fields.get("image_url")
        if image is not None and (not isinstance(image, str) or not image.startswith("https://") or any(c in image for c in " \n\r")):
            raise SourceStorageError("invalid_image_reference")
        record = PortfolioRecord(
            slug=slug,
            title=str(fields.get("title") or "").strip(),
            summary=str(fields.get("summary") or ""),
            description=fields.get("description"),
            role=fields.get("role"),
            stage=fields.get("stage"),
            document_ids=list(fields.get("document_ids") or []),
            outcomes=list(fields.get("outcomes") or []),
            skills=[str(item).strip() for item in fields.get("skills") or [] if str(item).strip()],
            image_url=image,
            links=list(fields.get("links") or []),
            display_order=int(fields.get("display_order") or 0),
            featured=bool(fields.get("featured")),
        )
        if not record.title or not record.document_ids:
            raise SourceStorageError("project_fields_missing")
        with self._lock:
            self.projects[slug] = record
            self._refresh_projects_locked()
            return self.projects[slug]

    def list_projects(self) -> list[PortfolioRecord]:
        return sorted(self.projects.values(), key=lambda item: (not item.featured, item.display_order, item.slug))

    def _refresh_projects_locked(self) -> None:
        for slug, record in list(self.projects.items()):
            errors = self._project_errors(record)
            self.projects[slug] = record.model_copy(
                update={"public_enabled": not errors, "consistency_errors": errors}
            )

    def _project_errors(self, record: PortfolioRecord) -> list[str]:
        errors: list[str] = []
        texts: list[str] = []
        for document_id in record.document_ids:
            document = self.published.get(document_id)
            if document is None:
                errors.append("linked_document_not_published")
                continue
            texts.append(f"{document.title}\n{document.body}")
        haystack = "\n".join(texts).casefold()
        for skill in record.skills:
            if skill.casefold() not in haystack:
                errors.append("skill_not_in_source")
        return list(dict.fromkeys(errors))

    def transfer_inputs(self) -> tuple[list[KnowledgeDocument], list[DocumentRelation]]:
        return list(self.documents.values()), list(self.draft_relations.values())

    def published_documents(self) -> list[KnowledgeDocument]:
        return [self.published[key] for key in sorted(self.published)]

    def published_relation_list(self) -> list[DocumentRelation]:
        return [self.published_relations[key] for key in sorted(self.published_relations)]

    def published_progress(self) -> dict[str, ReviewProgressEntry]:
        return dict(self.progress)

    def published_chunk_ids_containing(self, query: str) -> list[str]:
        needle = query.casefold()
        found = {
            str(chunk["note_id"])
            for chunk in self.chunks.values()
            if chunk["note_id"] in self.published and needle in str(chunk.get("text") or "").casefold()
        }
        return sorted(found)

    def public_display_payload(self) -> dict[str, Any] | None:
        if not self.projects:
            return None
        projects = []
        for record in self.list_projects():
            if not record.public_enabled:
                continue
            projects.append(
                {
                    "slug": record.slug,
                    "title": record.title,
                    "summary": record.summary,
                    "description": record.description,
                    "role": record.role,
                    "stage": record.stage,
                    "document_ids": list(record.document_ids),
                    "outcomes": [
                        {"text": item["text"], "scope": item["scope"], "verified": bool(item.get("verified"))}
                        for item in record.outcomes
                        if item.get("text") and item.get("scope") in {"personal", "team"}
                    ],
                    "skills": list(record.skills),
                    "image_url": record.image_url,
                    "links": list(record.links),
                    "display_order": record.display_order,
                    "featured": record.featured,
                }
            )
        return {"synthetic": False, "projects": projects}
