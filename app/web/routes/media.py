"""Stored screenshots: served only to logged-in members, never public."""
from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, Response

from ...storage import resolve
from ..deps import current_user

router = APIRouter()


@router.get("/media/{rel:path}")
def media(request: Request, rel: str):
    current_user(request)
    path = resolve(rel)
    if path is None:
        return Response(status_code=404)
    return FileResponse(path, headers={"Cache-Control": "private, max-age=86400",
                                       "X-Content-Type-Options": "nosniff"})
