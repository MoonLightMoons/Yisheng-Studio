"""Explicit group knowledge branches and immutable version selection."""

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from ..storage.knowledge_store import KnowledgeStore
from .audio_groups import _error, _store

router = APIRouter(prefix="/api/v1/projects/{pid}/audio-groups/{gid}/knowledge")


class BranchCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str = Field(min_length=1, max_length=200)


def store(request, pid):
    return KnowledgeStore(_store(request, pid).projects)


def fail(error):
    if isinstance(error, FileNotFoundError):
        raise HTTPException(
            404, detail=_error("KNOWLEDGE_NOT_FOUND", "知识分支或版本不存在")
        ) from None
    raise HTTPException(422, detail=_error("KNOWLEDGE_SCOPE_MISMATCH", str(error))) from None


@router.get("/branches")
async def branches(
    pid: str,
    gid: str,
    request: Request,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    try:
        items = store(request, pid).branches(pid, gid)
        return {
            "items": items[offset : offset + limit],
            "total": len(items),
            "limit": limit,
            "offset": offset,
        }
    except (OSError, ValueError) as error:
        fail(error)


@router.post("/branches", status_code=201)
async def create_branch(pid: str, gid: str, body: BranchCreate, request: Request):
    knowledge = store(request, pid)
    try:
        async with knowledge.projects.mutation_lock(pid):
            branch, version = knowledge.create_branch(pid, gid, body.name)
        return {"branch": branch, "version": version}
    except (OSError, ValueError) as error:
        fail(error)


@router.get("/branches/{bid}/versions")
async def versions(
    pid: str,
    gid: str,
    bid: str,
    request: Request,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    try:
        values = store(request, pid).versions(pid, gid, bid)
        return {
            "items": [version_summary(v) for v in values[offset : offset + limit]],
            "total": len(values),
            "limit": limit,
            "offset": offset,
        }
    except (OSError, ValueError) as error:
        fail(error)


def version_summary(value):
    return {
        **value.model_dump(mode="json", exclude={"items"}),
        "item_count": len(value.items),
        "inferred_count": sum(i.certainty == "inferred" for i in value.items),
    }


@router.get("/branches/{bid}/versions/{vid}")
async def version(pid: str, gid: str, bid: str, vid: str, request: Request):
    try:
        return store(request, pid).load(pid, gid, bid, vid, check_order=False)
    except (OSError, ValueError) as error:
        fail(error)
