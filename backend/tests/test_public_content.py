"""Public content projection. Uses temporary fixtures only.

These tests do not read the operator vault, do not write review progress,
and do not open Neo4j.
"""

from __future__ import annotations

import json
from pathlib import Path

import yaml
from fastapi.testclient import TestClient

from app.knowledge.legacy import review_corpus
from app.knowledge.models import DocumentRelation, KnowledgeDocument
from app.knowledge.public_content import (
    PublicDisplay,
    build_public_site,
    load_public_site_from_env,
    resolve_citations,
)
from app.knowledge.review_service import ReviewProgressEntry
from app.main import app

_HASH = "ab" * 32
_POLICY = {
    "approved_date": "2026-01-01",
    "approved_categories": ["프로젝트 상세 내용"],
    "third_party_handling": "anonymized_only",
    "default": "private",
    "unverified": "exclude_from_rag",
    "allowed_relation_status": "source_reviewed",
}
_FORBIDDEN = {
    "body",
    "source_path",
    "basis",
    "basis_hash",
    "content_hash",
    "embedding_input_hash",
    "metadata_hash",
    "embedding",
    "review_notes",
    "accepted_decisions",
    "extra_metadata",
}


def _doc(
    document_id: str,
    document_type: str,
    title: str,
    *,
    body: str = "BODY-SENTINEL",
    visibility: str = "public",
    verified: bool = True,
    review_status: str = "source_reviewed",
    approval: str = "approved_2026-01-01",
    retrieval_policy: str = "rag",
) -> KnowledgeDocument:
    return KnowledgeDocument(
        id=document_id,
        type=document_type,
        title=title,
        body=body,
        source=["fixture"],
        source_form="list",
        visibility=visibility,
        verified=verified,
        review_status=review_status,
        approval=approval,
        verification_scope="fixture",
        retrieval_policy=retrieval_policy,
        publication_categories=["프로젝트 상세 내용"],
        third_party="anonymized",
        content_hash=_HASH,
        embedding_input_hash=_HASH,
        metadata_hash=_HASH,
    )


def _relation(source: str, relation_type: str, target: str, status: str = "source_reviewed") -> DocumentRelation:
    return DocumentRelation(
        source_id=source,
        relation_type=relation_type,
        target_id=target,
        status=status,
        basis="BASIS-SENTINEL",
        basis_hash=_HASH,
    )


def _progress(documents, relations, approved: set[str], held: set[str] | None = None) -> dict[str, ReviewProgressEntry]:
    records, _unused = review_corpus(documents, relations, _POLICY)
    progress: dict[str, ReviewProgressEntry] = {}
    for record in records:
        if record.document_id in approved:
            progress[record.document_id] = ReviewProgressEntry(
                document_id=record.document_id,
                disposition="approve",
                accepted_decisions=list(record.required_decisions),
            )
        elif held and record.document_id in held:
            progress[record.document_id] = ReviewProgressEntry(
                document_id=record.document_id,
                disposition="hold",
                accepted_decisions=[],
            )
    return progress


def _keys(value: object):
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from _keys(item)
    elif isinstance(value, list):
        for item in value:
            yield from _keys(item)


def test_missing_policy_refuses_without_publishing() -> None:
    documents = [_doc("PUB-A", "projects", "Public alpha")]
    try:
        build_public_site(documents, [], None, {})
    except Exception as exc:
        assert getattr(exc, "code", "") == "publication_policy_missing"
    else:
        raise AssertionError("missing policy must refuse")


def test_only_explicitly_approved_documents_are_public() -> None:
    documents = [
        _doc("PUB-A", "projects", "Public alpha"),
        _doc("HELD-1", "projects", "Held sentinel"),
        _doc("PRIV-1", "private", "Private sentinel", visibility="private", retrieval_policy="excluded"),
        _doc("DRAFT-1", "projects", "Draft sentinel", verified=False, review_status="draft", approval="pending"),
        _doc("LEG-1", "projects", "Legacy sentinel"),
        _doc("CONT-1", "contact", "Contact sentinel", retrieval_policy="display_only"),
    ]
    relations = [_relation("PUB-A", "RELATED_TO", "LEG-1")]
    progress = _progress(documents, relations, {"PUB-A"}, {"HELD-1"})
    site = build_public_site(documents, relations, _POLICY, progress)
    payload = site.model_dump()
    encoded = json.dumps(payload, ensure_ascii=False)
    assert [project.slug for project in site.projects] == ["pub-a"]
    assert [node.id for node in site.graph.nodes] == ["PUB-A"]
    assert site.graph.edges == []
    assert "Held sentinel" not in encoded
    assert "Private sentinel" not in encoded
    assert "Draft sentinel" not in encoded
    assert "Legacy sentinel" not in encoded
    assert "Contact sentinel" not in encoded
    assert "BODY-SENTINEL" not in encoded
    assert "BASIS-SENTINEL" not in encoded
    assert _FORBIDDEN.isdisjoint(set(_keys(payload)))


def test_graph_keeps_only_public_endpoints_and_public_types() -> None:
    documents = [
        _doc("PUB-A", "projects", "Public alpha"),
        _doc("PUB-B", "values", "Public beta"),
        _doc("PRIV-1", "private", "Private sentinel", visibility="private", retrieval_policy="excluded"),
    ]
    relations = [
        _relation("PUB-A", "RELATED_TO", "PUB-B"),
        _relation("PUB-A", "RELATED_TO", "PRIV-1"),
        _relation("PUB-A", "CONTACT_OF", "PUB-B"),
        _relation("PUB-B", "ELABORATES", "PUB-A", status="draft"),
    ]
    site = build_public_site(
        documents,
        relations,
        _POLICY,
        _progress(documents, relations, {"PUB-A", "PUB-B", "PRIV-1"}),
    )
    assert {node.id for node in site.graph.nodes} == {"PUB-A", "PUB-B"}
    assert [(edge.source, edge.relation_type, edge.target) for edge in site.graph.edges] == [
        ("PUB-A", "RELATED_TO", "PUB-B")
    ]
    encoded = json.dumps(site.model_dump(), ensure_ascii=False)
    assert "Private sentinel" not in encoded
    assert "BASIS-SENTINEL" not in encoded
    assert site.graph.synthetic is False


def test_absent_relations_are_not_invented() -> None:
    documents = [
        _doc("PUB-A", "projects", "Public alpha"),
        _doc("PUB-B", "values", "Public beta"),
    ]
    site = build_public_site(documents, [], _POLICY, _progress(documents, [], {"PUB-A", "PUB-B"}))
    assert len(site.graph.nodes) == 2
    assert site.graph.edges == []


def test_project_display_keeps_verified_outcomes_and_drops_private_links() -> None:
    documents = [
        _doc("PUB-A", "projects", "Public alpha"),
        _doc("PUB-B", "project_contribution", "Public role"),
        _doc("PRIV-1", "private", "Private sentinel", visibility="private", retrieval_policy="excluded"),
    ]
    display = PublicDisplay.model_validate(
        {
            "synthetic": False,
            "projects": [
                {
                    "slug": "alpha",
                    "title": "Alpha card",
                    "summary": "Approved one line",
                    "description": "Approved description",
                    "role": "Personal role",
                    "stage": "Build",
                    "document_ids": ["PUB-A", "PUB-B"],
                    "outcomes": [
                        {"text": "Checked personal result", "verified": True, "scope": "personal"},
                        {"text": "Unchecked team result", "verified": False, "scope": "team"},
                        {"text": "Checked team result", "verified": True, "scope": "team"},
                    ],
                    "skills": ["TypeScript"],
                    "links": [{"label": "Site", "href": "https://example.com/alpha"}],
                    "display_order": 2,
                    "featured": True,
                },
                {
                    "slug": "hidden",
                    "title": "Should stay hidden",
                    "document_ids": ["PUB-A", "PRIV-1"],
                    "outcomes": [],
                },
            ],
        }
    )
    site = build_public_site(
        documents,
        [],
        _POLICY,
        _progress(documents, [], {"PUB-A", "PUB-B", "PRIV-1"}),
        display,
    )
    assert len(site.projects) == 1
    project = site.projects[0]
    assert project.slug == "alpha"
    assert project.document_ids == ["PUB-A", "PUB-B"]
    assert [outcome.text for outcome in project.outcomes] == [
        "Checked personal result",
        "Checked team result",
    ]
    assert [outcome.scope for outcome in project.outcomes] == ["personal", "team"]
    assert project.role == "Personal role"
    assert project.featured is True
    encoded = json.dumps(site.model_dump(), ensure_ascii=False)
    assert "Unchecked team result" not in encoded
    assert "Should stay hidden" not in encoded
    assert "Private sentinel" not in encoded
    assert site.graph.nodes[0].href == "/work/alpha" or any(node.href == "/work/alpha" for node in site.graph.nodes)


def test_citation_resolve_does_not_reveal_hidden_ids() -> None:
    documents = [
        _doc("PUB-A", "projects", "Public alpha"),
        _doc("PRIV-1", "private", "Private sentinel", visibility="private", retrieval_policy="excluded"),
    ]
    site = build_public_site(documents, [], _POLICY, _progress(documents, [], {"PUB-A"}))
    found = resolve_citations(site, ["MISSING-SENTINEL", "PRIV-1", "PUB-A", "PUB-A"])
    assert [item.model_dump() for item in found] == [
        {"id": "PUB-A", "title": "Public alpha", "category": "projects"}
    ]


def test_contact_document_stays_out_of_the_graph() -> None:
    documents = [_doc("CONT-1", "contact", "Contact sentinel", retrieval_policy="display_only")]
    records, _unused = review_corpus(documents, [], _POLICY)
    progress = {
        records[0].document_id: ReviewProgressEntry(
            document_id="CONT-1",
            disposition="approve",
            accepted_decisions=list(records[0].required_decisions),
        )
    }
    display = PublicDisplay.model_validate(
        {
            "contact_links": [
                {"document_id": "CONT-1", "label": "Mail", "href": "mailto:person@example.com"}
            ]
        }
    )
    site = build_public_site(documents, [], _POLICY, progress, display)
    assert site.graph.nodes == []
    assert [link.href for link in site.contact_links] == ["mailto:person@example.com"]
    assert "Contact sentinel" not in json.dumps(site.model_dump(), ensure_ascii=False)


def _note(root: Path, name: str, meta: dict, body: str) -> None:
    path = root / "vault" / "notes" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("---\n" + yaml.safe_dump(meta, allow_unicode=True, sort_keys=False) + "---\n" + body, encoding="utf-8")


def _configure(monkeypatch, root: Path, *, progress: dict | None, policy: bool = True) -> None:
    vault = root / "vault"
    vault.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("KNOWLEDGE_VAULT_PATH", str(vault))
    if policy:
        policy_path = root / "policy.json"
        policy_path.write_text(
            json.dumps(
                {
                    "approved_date": "2026-01-01",
                    "approved_categories": ["프로젝트 상세 내용"],
                    "third_party": "anonymized_only",
                }
            ),
            encoding="utf-8",
        )
        monkeypatch.setenv("KNOWLEDGE_POLICY_PATH", str(policy_path))
    else:
        monkeypatch.setenv("KNOWLEDGE_POLICY_PATH", str(root / "missing-policy.json"))
    if progress is None:
        monkeypatch.delenv("KNOWLEDGE_REVIEW_PROGRESS", raising=False)
    else:
        progress_path = root / "progress.json"
        progress_path.write_text(json.dumps({"entries": progress}), encoding="utf-8")
        monkeypatch.setenv("KNOWLEDGE_REVIEW_PROGRESS", str(progress_path))
    monkeypatch.delenv("KNOWLEDGE_PUBLIC_DISPLAY", raising=False)


def _common() -> dict:
    return {
        "visibility": "public",
        "verified": True,
        "source": "fixture",
        "status": "source_reviewed",
        "approval": "approved_2026-01-01",
        "verification_scope": "fixture",
        "retrieval_policy": "rag",
        "publication_categories": ["프로젝트 상세 내용"],
        "third_party": "anonymized",
        "relations": [],
    }


def test_http_returns_empty_site_when_nothing_is_approved(tmp_path: Path, monkeypatch) -> None:
    meta = _common()
    _note(tmp_path, "one.md", {"id": "UNAPPROVED-1", "type": "projects", "title": "Unapproved sentinel", **meta}, "BODY-SENTINEL")
    _configure(monkeypatch, tmp_path, progress={})
    client = TestClient(app)
    response = client.get("/api/v1/public/projects")
    assert response.status_code == 200
    assert response.json() == {"projects": []}
    graph = client.get("/api/v1/public/graph")
    assert graph.status_code == 200
    assert graph.json()["nodes"] == []
    assert graph.json()["edges"] == []
    assert graph.json()["synthetic"] is False
    assert "Unapproved sentinel" not in response.text
    assert "BODY-SENTINEL" not in graph.text


def test_http_blocks_private_draft_and_unapproved_and_hides_internal_fields(tmp_path: Path, monkeypatch) -> None:
    meta = _common()
    _note(
        tmp_path,
        "alpha.md",
        {
            "id": "PUB-A",
            "type": "projects",
            "title": "Public alpha",
            **meta,
            "relations": [
                {"type": "RELATED_TO", "target_id": "PUB-B", "status": "source_reviewed", "basis": "BASIS-SENTINEL"},
                {"type": "CONTACT_OF", "target_id": "PUB-B", "status": "source_reviewed", "basis": "BASIS-SENTINEL"},
                {"type": "RELATED_TO", "target_id": "PRIV-1", "status": "source_reviewed", "basis": "BASIS-SENTINEL"},
            ],
        },
        "BODY-SENTINEL",
    )
    _note(tmp_path, "beta.md", {"id": "PUB-B", "type": "values", "title": "Public beta", **meta}, "BODY-SENTINEL")
    private = dict(meta)
    private["visibility"] = "private"
    private["retrieval_policy"] = "excluded"
    _note(tmp_path, "private.md", {"id": "PRIV-1", "type": "private", "title": "Private sentinel", **private}, "BODY-SENTINEL")
    draft = dict(meta)
    draft["verified"] = False
    draft["status"] = "draft"
    draft["approval"] = "pending"
    _note(tmp_path, "draft.md", {"id": "DRAFT-1", "type": "projects", "title": "Draft sentinel", **draft}, "BODY-SENTINEL")
    _note(tmp_path, "legacy.md", {"id": "LEG-1", "type": "projects", "title": "Legacy sentinel", **meta}, "BODY-SENTINEL")
    from app.knowledge.importer import import_vault

    imported = import_vault(tmp_path / "vault")
    progress = _progress(imported.documents, imported.relations, {"PUB-A", "PUB-B", "PRIV-1", "DRAFT-1"})
    _configure(
        monkeypatch,
        tmp_path,
        progress={key: value.model_dump() for key, value in progress.items()},
    )
    client = TestClient(app)
    projects = client.get("/api/v1/public/projects")
    graph = client.get("/api/v1/public/graph")
    missing = client.get("/api/v1/public/projects/does-not-exist")
    private_slug = client.get("/api/v1/public/projects/priv-1")
    citations = client.post(
        "/api/v1/public/citations/resolve",
        json={"ids": ["MISSING-SENTINEL", "PRIV-1", "DRAFT-1", "LEG-1", "PUB-A"]},
    )
    assert projects.status_code == 200
    assert [item["slug"] for item in projects.json()["projects"]] == ["pub-a"]
    assert graph.status_code == 200
    assert {node["id"] for node in graph.json()["nodes"]} == {"PUB-A", "PUB-B"}
    assert graph.json()["edges"] == [
        {
            "id": "PUB-A|RELATED_TO|PUB-B",
            "source": "PUB-A",
            "target": "PUB-B",
            "relation_type": "RELATED_TO",
            "description": None,
        }
    ]
    assert missing.status_code == private_slug.status_code == 404
    assert missing.json() == private_slug.json() == {"detail": "not_found"}
    assert citations.status_code == 200
    assert citations.json() == {"citations": [{"id": "PUB-A", "title": "Public alpha", "category": "projects"}]}
    combined = projects.text + graph.text + citations.text
    for hidden in ("Private sentinel", "Draft sentinel", "Legacy sentinel", "BODY-SENTINEL", "BASIS-SENTINEL", "PRIV-1", "MISSING-SENTINEL"):
        assert hidden not in combined
    assert _FORBIDDEN.isdisjoint(set(_keys(projects.json())) | set(_keys(graph.json())) | set(_keys(citations.json())))


def test_http_refuses_when_policy_or_source_is_missing(tmp_path: Path, monkeypatch) -> None:
    _note(tmp_path, "one.md", {"id": "PUB-A", "type": "projects", "title": "Public alpha", **_common()}, "BODY-SENTINEL")
    _configure(monkeypatch, tmp_path, progress={}, policy=False)
    client = TestClient(app)
    refused = client.get("/api/v1/public/profile")
    assert refused.status_code == 503
    assert refused.json() == {"detail": "publication_policy_missing"}
    assert "Public alpha" not in refused.text
    monkeypatch.delenv("KNOWLEDGE_VAULT_PATH", raising=False)
    monkeypatch.delenv("KNOWLEDGE_POLICY_PATH", raising=False)
    unconfigured = client.get("/api/v1/public/graph")
    assert unconfigured.status_code == 503
    assert unconfigured.json() == {"detail": "content_source_not_configured"}


def test_public_modules_do_not_reference_neo4j() -> None:
    root = Path(__file__).resolve().parents[1] / "app"
    for relative in ("knowledge/public_content.py", "api/public_content.py"):
        source = (root / relative).read_text(encoding="utf-8").lower()
        assert "import neo4j" not in source
        assert "from app.database" not in source
        assert "execute_write" not in source
        assert "session.run" not in source


def test_env_loader_reads_only_the_configured_temporary_vault(tmp_path: Path, monkeypatch) -> None:
    _note(tmp_path, "one.md", {"id": "PUB-A", "type": "projects", "title": "Public alpha", **_common()}, "BODY-SENTINEL")
    _configure(
        monkeypatch,
        tmp_path,
        progress={
            "PUB-A": {"document_id": "PUB-A", "disposition": "approve", "accepted_decisions": []}
        },
    )
    site = load_public_site_from_env()
    assert [project.slug for project in site.projects] == ["pub-a"]
    assert "BODY-SENTINEL" not in json.dumps(site.model_dump(), ensure_ascii=False)
