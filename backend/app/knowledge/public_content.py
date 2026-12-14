"""Public website projection.

A document that is eligible for RAG is not automatically eligible for the
public website. Website publication requires an explicit review disposition
of ``approve``, a complete review selection, and the RAG publication gate.
Private, held, draft, and display-only records stay out. Management-only
relations stay out of the public graph. This module does not read or write
Neo4j.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.ingestion.publication_policy import PublicationPolicyError
from app.ingestion.schema_allowlist import ALLOWED_NOTE_TYPES, ALLOWED_RELATION_TYPES
from app.knowledge.importer import import_vault
from app.knowledge.legacy import ReviewSelection, display_publishable, rag_publishable, review_corpus
from app.knowledge.models import DocumentRelation, KnowledgeDocument
from app.knowledge.publication import load_strict_publication_policy
from app.knowledge.review_service import ReviewProgressEntry, load_progress

_SLUG = re.compile(r"^[a-z0-9-]{1,80}$")
_PUBLIC_GRAPH_RELATION_TYPES = ALLOWED_RELATION_TYPES


class PublicContentError(Exception):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class PublicLink(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str
    href: str


class PublicProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: str
    summary: str = ""


class PublicOutcome(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str
    scope: Literal["personal", "team"]


class PublicProject(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: str
    title: str
    summary: str = ""
    description: str | None = None
    role: str | None = None
    stage: str | None = None
    document_ids: list[str]
    outcomes: list[PublicOutcome] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    image_url: str | None = None
    links: list[PublicLink] = Field(default_factory=list)
    display_order: int = 0
    featured: bool = False
    synthetic: bool = False


class PublicExperience(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    title: str
    organization: str = ""
    period: str = ""
    summary: str = ""


class PublicAward(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    title: str
    issuer: str = ""
    period: str = ""
    summary: str = ""


class PublicSkill(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    label: str
    group: str = ""


class PublicValue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    title: str
    summary: str = ""


class PublicGraphNode(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    label: str
    category: str
    summary: str | None = None
    href: str | None = None


class PublicGraphEdge(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    source: str
    target: str
    relation_type: str
    description: str | None = None


class PublicGraph(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nodes: list[PublicGraphNode]
    edges: list[PublicGraphEdge]
    synthetic: bool = False


class PublicCitation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    title: str
    category: str


class PublicSite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profile: PublicProfile | None = None
    projects: list[PublicProject] = Field(default_factory=list)
    experience: list[PublicExperience] = Field(default_factory=list)
    education: list[PublicExperience] = Field(default_factory=list)
    awards: list[PublicAward] = Field(default_factory=list)
    skills: list[PublicSkill] = Field(default_factory=list)
    values: list[PublicValue] = Field(default_factory=list)
    graph: PublicGraph
    contact_links: list[PublicLink] = Field(default_factory=list)
    synthetic: bool = False


class _OutcomeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=240)
    verified: bool
    scope: Literal["personal", "team"]


class _LinkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1, max_length=80)
    href: str


class _ProjectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: str
    title: str = Field(min_length=1, max_length=160)
    summary: str = Field(default="", max_length=280)
    description: str | None = Field(default=None, max_length=2000)
    role: str | None = Field(default=None, max_length=240)
    stage: str | None = Field(default=None, max_length=80)
    document_ids: list[str] = Field(min_length=1)
    outcomes: list[_OutcomeIn] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    image_url: str | None = None
    links: list[_LinkIn] = Field(default_factory=list)
    display_order: int = 0
    featured: bool = False


class _ProfileIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str
    display_name: str = Field(min_length=1, max_length=80)
    summary: str = Field(default="", max_length=500)


class _ResumeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str
    title: str = Field(min_length=1, max_length=160)
    organization: str = Field(default="", max_length=160)
    period: str = Field(default="", max_length=80)
    summary: str = Field(default="", max_length=500)


class _AwardIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str
    title: str = Field(min_length=1, max_length=160)
    issuer: str = Field(default="", max_length=160)
    period: str = Field(default="", max_length=80)
    summary: str = Field(default="", max_length=500)


class _SkillIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str
    label: str = Field(min_length=1, max_length=80)
    group: str = Field(default="", max_length=80)


class _ValueIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str
    title: str = Field(min_length=1, max_length=160)
    summary: str = Field(default="", max_length=500)


class _ContactIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str
    label: str = Field(min_length=1, max_length=80)
    href: str


class PublicDisplay(BaseModel):
    """Admin-editable public copy. It cannot publish a document by itself."""

    model_config = ConfigDict(extra="forbid")

    synthetic: bool = False
    profile: _ProfileIn | None = None
    projects: list[_ProjectIn] | None = None
    experience: list[_ResumeIn] | None = None
    education: list[_ResumeIn] | None = None
    awards: list[_AwardIn] | None = None
    skills: list[_SkillIn] | None = None
    values: list[_ValueIn] | None = None
    contact_links: list[_ContactIn] | None = None
    relation_descriptions: dict[str, str] = Field(default_factory=dict)


def _require_policy(policy: dict | None) -> dict:
    if not policy or not policy.get("approved_categories"):
        raise PublicContentError("publication_policy_missing")
    return policy


def _public_href(value: str) -> str:
    if any(char in value for char in (" ", "\n", "\r")):
        raise PublicContentError("public_display_invalid")
    if value.startswith("https://") or value.startswith("mailto:"):
        return value
    raise PublicContentError("public_display_invalid")


def _https_image(value: str | None) -> str | None:
    if value is None:
        return None
    if any(char in value for char in (" ", "\n", "\r")) or not value.startswith("https://"):
        raise PublicContentError("public_display_invalid")
    return value


def _slug(value: str) -> str:
    if not _SLUG.match(value):
        raise PublicContentError("public_display_invalid")
    return value


def _auto_slug(document_id: str) -> str | None:
    slug = re.sub(r"[^a-z0-9]+", "-", document_id.lower()).strip("-")[:80]
    if not slug or not _SLUG.match(slug):
        return None
    return slug


def _selection(entry: ReviewProgressEntry) -> ReviewSelection:
    return ReviewSelection(
        document_id=entry.document_id,
        accepted_decisions=list(entry.accepted_decisions),
    )


def _website_public_ids(
    documents: list[KnowledgeDocument],
    relations: list[DocumentRelation],
    policy: dict,
    progress: dict[str, ReviewProgressEntry],
) -> set[str]:
    records, _unused = review_corpus(documents, relations, policy)
    allowed: set[str] = set()
    for record in records:
        entry = progress.get(record.document_id)
        if entry is None or entry.disposition != "approve":
            continue
        if record.document_type not in ALLOWED_NOTE_TYPES:
            continue
        if not rag_publishable(record, _selection(entry)):
            continue
        allowed.add(record.document_id)
    return allowed


def _display_approved_ids(
    documents: list[KnowledgeDocument],
    relations: list[DocumentRelation],
    policy: dict,
    progress: dict[str, ReviewProgressEntry],
) -> set[str]:
    records, _unused = review_corpus(documents, relations, policy)
    allowed: set[str] = set()
    for record in records:
        entry = progress.get(record.document_id)
        if entry is None or entry.disposition != "approve":
            continue
        if display_publishable(record, _selection(entry)):
            allowed.add(record.document_id)
    return allowed


def _relation_public(relation: DocumentRelation, public_ids: set[str]) -> bool:
    if relation.relation_type not in _PUBLIC_GRAPH_RELATION_TYPES:
        return False
    if relation.status != "source_reviewed":
        return False
    if relation.source_id not in public_ids or relation.target_id not in public_ids:
        return False
    return True


def _description(descriptions: dict[str, str], relation: DocumentRelation) -> str | None:
    text = descriptions.get(relation.relation_key, "").strip()
    if not text or len(text) > 240 or "\n" in text or "\r" in text:
        return None
    return text


def _projects_from_display(
    items: list[_ProjectIn],
    public_ids: set[str],
    *,
    synthetic: bool,
) -> list[PublicProject]:
    projects: list[PublicProject] = []
    seen: set[str] = set()
    for item in items:
        slug = _slug(item.slug)
        if slug in seen:
            raise PublicContentError("public_display_invalid")
        if any(document_id not in public_ids for document_id in item.document_ids):
            continue
        seen.add(slug)
        projects.append(
            PublicProject(
                slug=slug,
                title=item.title.strip(),
                summary=item.summary.strip(),
                description=item.description.strip() if item.description else None,
                role=item.role.strip() if item.role else None,
                stage=item.stage.strip() if item.stage else None,
                document_ids=list(item.document_ids),
                outcomes=[
                    PublicOutcome(text=outcome.text.strip(), scope=outcome.scope)
                    for outcome in item.outcomes
                    if outcome.verified
                ],
                skills=[skill.strip() for skill in item.skills if skill.strip()],
                image_url=_https_image(item.image_url),
                links=[PublicLink(label=link.label.strip(), href=_public_href(link.href)) for link in item.links],
                display_order=item.display_order,
                featured=item.featured,
                synthetic=synthetic,
            )
        )
    return projects


def _auto_projects(
    documents: list[KnowledgeDocument],
    public_ids: set[str],
    *,
    synthetic: bool,
) -> list[PublicProject]:
    projects: list[PublicProject] = []
    seen: set[str] = set()
    for document in sorted((item for item in documents if item.id in public_ids and item.type == "projects"), key=lambda item: item.id):
        slug = _auto_slug(document.id)
        if slug is None or slug in seen:
            continue
        seen.add(slug)
        projects.append(
            PublicProject(
                slug=slug,
                title=document.title.strip(),
                summary="",
                document_ids=[document.id],
                display_order=len(projects),
                synthetic=synthetic,
            )
        )
    return projects


def _auto_rows(
    documents: list[KnowledgeDocument],
    public_ids: set[str],
    document_type: str,
) -> list[KnowledgeDocument]:
    return sorted(
        (item for item in documents if item.id in public_ids and item.type == document_type),
        key=lambda item: item.id,
    )


def _profile_summary(body: str) -> str:
    """First paragraph of the published profile. Headings are not copied."""
    for block in re.split(r"\n\s*\n", body.strip()):
        text = block.strip()
        if text and not text.startswith("#"):
            return text if len(text) <= 600 else ""
    return ""


def _href_for(document_id: str, projects: list[PublicProject]) -> str | None:
    matches = [project for project in projects if document_id in project.document_ids]
    if not matches:
        return None
    matches.sort(key=lambda project: (not project.featured, project.display_order, project.slug))
    return f"/work/{matches[0].slug}"


def build_public_site(
    documents: list[KnowledgeDocument],
    relations: list[DocumentRelation],
    policy: dict | None,
    progress: dict[str, ReviewProgressEntry],
    display: PublicDisplay | None = None,
) -> PublicSite:
    """Project approved records into public response models.

    Missing policy refuses the projection. An empty approval set returns an
    empty site. Relation evidence (``basis``) is never copied.
    """

    policy = _require_policy(policy)
    overlay = display or PublicDisplay()
    public_ids = _website_public_ids(documents, relations, policy, progress)
    display_ids = _display_approved_ids(documents, relations, policy, progress)
    by_id = {document.id: document for document in documents}

    if overlay.projects is None:
        projects = _auto_projects(documents, public_ids, synthetic=overlay.synthetic)
    else:
        projects = _projects_from_display(overlay.projects, public_ids, synthetic=overlay.synthetic)
    projects.sort(key=lambda project: (not project.featured, project.display_order, project.slug))

    profile: PublicProfile | None = None
    if overlay.profile is not None and overlay.profile.document_id in public_ids:
        profile = PublicProfile(
            display_name=overlay.profile.display_name.strip(),
            summary=overlay.profile.summary.strip(),
        )
    elif overlay.profile is None:
        # A display-only profile is public on the site and absent from search.
        profiles = _auto_rows(documents, public_ids | display_ids, "profile")
        if len(profiles) == 1:
            profile = PublicProfile(
                display_name=profiles[0].title.strip(), summary=_profile_summary(profiles[0].body)
            )

    def experience_rows(items: list[_ResumeIn] | None, document_type: str) -> list[PublicExperience]:
        if items is None:
            return [
                PublicExperience(id=document.id, title=document.title.strip())
                for document in _auto_rows(documents, public_ids, document_type)
            ]
        return [
            PublicExperience(
                id=item.document_id,
                title=item.title.strip(),
                organization=item.organization.strip(),
                period=item.period.strip(),
                summary=item.summary.strip(),
            )
            for item in items
            if item.document_id in public_ids
        ]

    awards = (
        [
            PublicAward(id=document.id, title=document.title.strip())
            for document in _auto_rows(documents, public_ids, "awards")
        ]
        if overlay.awards is None
        else [
            PublicAward(
                id=item.document_id,
                title=item.title.strip(),
                issuer=item.issuer.strip(),
                period=item.period.strip(),
                summary=item.summary.strip(),
            )
            for item in overlay.awards
            if item.document_id in public_ids
        ]
    )
    skills = (
        [
            PublicSkill(id=document.id, label=document.title.strip())
            for document in _auto_rows(documents, public_ids, "skills")
        ]
        if overlay.skills is None
        else [
            PublicSkill(id=item.document_id, label=item.label.strip(), group=item.group.strip())
            for item in overlay.skills
            if item.document_id in public_ids
        ]
    )
    values = (
        [
            PublicValue(id=document.id, title=document.title.strip())
            for document in _auto_rows(documents, public_ids, "values")
        ]
        if overlay.values is None
        else [
            PublicValue(id=item.document_id, title=item.title.strip(), summary=item.summary.strip())
            for item in overlay.values
            if item.document_id in public_ids
        ]
    )
    contact_links: list[PublicLink] = []
    if overlay.contact_links:
        for item in overlay.contact_links:
            if item.document_id not in public_ids and item.document_id not in display_ids:
                continue
            contact_links.append(PublicLink(label=item.label.strip(), href=_public_href(item.href)))

    nodes = [
        PublicGraphNode(
            id=document.id,
            label=document.title.strip() or document.id,
            category=document.type,
            href=_href_for(document.id, projects),
        )
        for document in sorted((by_id[item] for item in public_ids), key=lambda item: item.id)
    ]
    edges: list[PublicGraphEdge] = []
    for relation in relations:
        if not _relation_public(relation, public_ids):
            continue
        edges.append(
            PublicGraphEdge(
                id=relation.relation_key,
                source=relation.source_id,
                target=relation.target_id,
                relation_type=relation.relation_type,
                description=_description(overlay.relation_descriptions, relation),
            )
        )
    edges.sort(key=lambda edge: edge.id)
    return PublicSite(
        profile=profile,
        projects=projects,
        experience=experience_rows(overlay.experience, "career"),
        education=experience_rows(overlay.education, "education"),
        awards=awards,
        skills=skills,
        values=values,
        graph=PublicGraph(nodes=nodes, edges=edges, synthetic=overlay.synthetic),
        contact_links=contact_links,
        synthetic=overlay.synthetic,
    )


def resolve_citations(site: PublicSite, ids: list[str]) -> list[PublicCitation]:
    """Return title and category for public ids only.

    Missing and non-public ids are omitted, so the response does not reveal
    whether a hidden document exists.
    """

    by_id = {node.id: node for node in site.graph.nodes}
    found: list[PublicCitation] = []
    seen: set[str] = set()
    for document_id in ids:
        if document_id in seen or document_id not in by_id:
            continue
        seen.add(document_id)
        node = by_id[document_id]
        found.append(PublicCitation(id=node.id, title=node.label, category=node.category))
    return found


def load_display(path: str | None) -> PublicDisplay | None:
    if not path:
        return None
    file = Path(path)
    if not file.is_file():
        return None
    try:
        return PublicDisplay.model_validate(json.loads(file.read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        raise PublicContentError("public_display_invalid") from exc


def load_public_site_from_env() -> PublicSite:
    """Read the configured source.

    ``KNOWLEDGE_CONTENT_BACKEND=published`` uses published management records
    and does not open the vault. The default remains the local vault so the
    existing review workflow is unchanged. Neither mode writes Neo4j.
    """

    if os.environ.get("KNOWLEDGE_CONTENT_BACKEND") == "published":
        from app.knowledge.published_content import load_published_site

        return load_published_site()

    vault = os.environ.get("KNOWLEDGE_VAULT_PATH")
    policy_path = os.environ.get("KNOWLEDGE_POLICY_PATH")
    if not vault or not policy_path:
        raise PublicContentError("content_source_not_configured")
    try:
        policy = load_strict_publication_policy(policy_path)
    except PublicationPolicyError as exc:
        raise PublicContentError("publication_policy_missing") from exc
    progress_path = os.environ.get("KNOWLEDGE_REVIEW_PROGRESS")
    try:
        progress = load_progress(Path(progress_path)) if progress_path else {}
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        raise PublicContentError("review_progress_unreadable") from exc
    display = load_display(os.environ.get("KNOWLEDGE_PUBLIC_DISPLAY"))
    try:
        imported = import_vault(Path(vault))
    except OSError as exc:
        raise PublicContentError("content_source_not_configured") from exc
    return build_public_site(
        imported.documents,
        imported.relations,
        policy,
        progress,
        display,
    )
