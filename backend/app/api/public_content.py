"""Public portfolio routes.

Responses are public view models. They are not KnowledgeDocument records.
The handlers do not open Neo4j and do not write review files.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.knowledge.public_content import PublicContentError, load_public_site_from_env, resolve_citations

router = APIRouter(prefix="/api/v1/public", tags=["public"])


class CitationResolveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ids: list[str] = Field(default_factory=list, max_length=32)


def _site():
    try:
        return load_public_site_from_env()
    except PublicContentError as exc:
        raise HTTPException(status_code=503, detail=exc.code) from exc


@router.get("/profile")
def public_profile() -> dict:
    site = _site()
    return {"profile": None if site.profile is None else site.profile.model_dump()}


@router.get("/projects")
def public_projects() -> dict:
    site = _site()
    return {"projects": [project.model_dump() for project in site.projects]}


@router.get("/projects/{slug}")
def public_project(slug: str) -> dict:
    site = _site()
    for project in site.projects:
        if project.slug == slug:
            return {"project": project.model_dump()}
    raise HTTPException(status_code=404, detail="not_found")


@router.get("/resume")
def public_resume() -> dict:
    site = _site()
    return {
        "experience": [item.model_dump() for item in site.experience],
        "education": [item.model_dump() for item in site.education],
        "awards": [item.model_dump() for item in site.awards],
        "skills": [item.model_dump() for item in site.skills],
    }


@router.get("/values")
def public_values() -> dict:
    site = _site()
    return {"values": [item.model_dump() for item in site.values]}


@router.get("/graph")
def public_graph() -> dict:
    return _site().graph.model_dump()


@router.get("/settings")
def public_settings() -> dict:
    site = _site()
    return {"contact_links": [link.model_dump() for link in site.contact_links]}


@router.get("/contact")
def public_contact() -> dict:
    site = _site()
    return {"contact_links": [link.model_dump() for link in site.contact_links]}


@router.post("/citations/resolve")
def public_citations(body: CitationResolveIn) -> dict:
    site = _site()
    return {"citations": [item.model_dump() for item in resolve_citations(site, body.ids)]}
