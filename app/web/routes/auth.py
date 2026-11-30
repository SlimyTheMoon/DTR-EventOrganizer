"""Discord login / logout and the health check."""
import secrets

from fastapi import APIRouter, Request

from ... import discord_api
from ..deps import LoginRequired, redirect, start_session, templates

router = APIRouter()


@router.get("/auth/login")
async def login(request: Request):
    state = secrets.token_urlsafe(24)
    request.session["oauth_state"] = state
    return redirect(discord_api.authorize_url(state))


@router.get("/auth/callback")
async def callback(request: Request, code: str = "", state: str = ""):
    expected = request.session.pop("oauth_state", None)
    if not code or not expected or not secrets.compare_digest(state, expected):
        raise LoginRequired()
    token = await discord_api.exchange_code(code)
    member = await discord_api.oauth_member(token)
    if member is None:
        request.session.clear()
        return templates.TemplateResponse(request, "error.html", {"user": None,
            "message": "You are not a member of the DTR Discord server."}, status_code=403)
    du = member["user"]
    start_session(request, du["id"], member.get("nick") or du.get("global_name") or du["username"],
                  member.get("roles", []))
    return redirect("/")


@router.post("/auth/logout")
async def logout(request: Request):
    request.session.clear()
    return redirect("/")


@router.get("/healthz")
async def healthz():
    return {"ok": True}
