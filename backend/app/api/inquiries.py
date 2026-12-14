"""Visitor inquiry routes and their administrator counterpart."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from app.api.admin import require_admin
from app.config import get_settings
from app.inquiries import (
    PAGE_SIZE,
    InquiryError,
    InquiryStore,
    RequestLimiter,
    create_limiter,
    lookup_limiter,
    open_inquiry_store,
)
from app.rate_limit import client_host

router = APIRouter(prefix="/api/v1", tags=["inquiries"])

MAX_CONTENT = 2000
MAX_ANSWER = 5000
Status = Literal["open", "in_progress", "answered", "closed"]


def _plain(value: str) -> str:
    text = value.replace("\r\n", "\n").strip()
    if any(ord(char) < 32 and char not in "\n\t" or ord(char) == 127 for char in text):
        raise ValueError("control_characters")
    return text


def _filled(value: str) -> str:
    text = _plain(value)
    if not text:
        raise ValueError("empty")
    return text


class InquiryIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: Annotated[str, Field(max_length=MAX_CONTENT), AfterValidator(_filled)]
    ai_status: Literal["insufficient_evidence", "partial"] | None = None
    consent: Literal[True]


class LookupIn(BaseModel):
    """The token travels in the body so it does not reach URLs or access logs."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=40)
    token: str = Field(min_length=1, max_length=100)


class InquiryUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Status
    answer: Annotated[str, Field(max_length=MAX_ANSWER), AfterValidator(_plain)] = ""
    version: int


def _limit(limiter: RequestLimiter, request: Request) -> None:
    if not limiter.allow(client_host(request)):
        raise HTTPException(status_code=429, detail="too_many_requests")


def _error(exc: InquiryError) -> HTTPException:
    status = {"neo4j_unavailable": 503, "version_conflict": 409}.get(exc.code, 422)
    return HTTPException(status_code=status, detail=exc.code)


def _store() -> InquiryStore:
    try:
        return open_inquiry_store()
    except InquiryError as exc:
        raise _error(exc) from exc


@router.post("/inquiries", status_code=201)
def create_inquiry(payload: InquiryIn, request: Request, response: Response) -> dict:
    _limit(create_limiter, request)
    response.headers["Cache-Control"] = "no-store"
    try:
        inquiry_id, token = _store().create(payload.content, payload.ai_status)
    except InquiryError as exc:
        raise _error(exc) from exc
    return {"id": inquiry_id, "token": token}


@router.post("/inquiries/lookup")
def lookup_inquiry(payload: LookupIn, request: Request, response: Response) -> dict:
    _limit(lookup_limiter, request)
    response.headers["Cache-Control"] = "no-store"
    try:
        found = _store().lookup(payload.id.strip(), payload.token.strip())
    except InquiryError as exc:
        raise _error(exc) from exc
    if found is None:
        raise HTTPException(status_code=404, detail="inquiry_not_found")
    return found


@router.get("/admin/inquiries")
def list_inquiries(
    request: Request,
    status: Status | None = None,
    skip: int = Query(default=0, ge=0, le=100_000),
) -> dict:
    require_admin(request)
    settings = get_settings()
    days = settings.inquiry_retention_days
    try:
        store = _store()
        retention = {
            "days": days,
            "auto_delete": settings.inquiry_auto_delete,
            "expired": store.count_expired(days),
        }
        return {**store.list(status, skip), "page_size": PAGE_SIZE, "retention": retention}
    except InquiryError as exc:
        raise _error(exc) from exc


@router.get("/admin/inquiries/{inquiry_id}")
def get_inquiry(inquiry_id: str, request: Request) -> dict:
    require_admin(request)
    try:
        found = _store().get(inquiry_id)
    except InquiryError as exc:
        raise _error(exc) from exc
    if found is None:
        raise HTTPException(status_code=404, detail="inquiry_not_found")
    return found


@router.put("/admin/inquiries/{inquiry_id}")
def update_inquiry(inquiry_id: str, payload: InquiryUpdateIn, request: Request) -> dict:
    require_admin(request)
    try:
        saved = _store().update(
            inquiry_id, status=payload.status, answer=payload.answer, version=payload.version
        )
    except InquiryError as exc:
        raise _error(exc) from exc
    if saved is None:
        raise HTTPException(status_code=404, detail="inquiry_not_found")
    return saved


@router.delete("/admin/inquiries/{inquiry_id}")
def delete_inquiry(inquiry_id: str, request: Request, confirm: str = Query(max_length=40)) -> dict:
    """Permanent. ``confirm`` repeats the id so a stray request deletes nothing."""
    require_admin(request)
    if confirm != inquiry_id:
        raise HTTPException(status_code=422, detail="confirmation_mismatch")
    try:
        deleted = _store().delete(inquiry_id)
    except InquiryError as exc:
        raise _error(exc) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail="inquiry_not_found")
    return {"deleted": inquiry_id}
