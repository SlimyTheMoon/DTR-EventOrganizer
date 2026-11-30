"""Role permissions and general settings (credit limit, /gc text, optional announcements)."""
from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import select

from ... import discord_api
from ...db import SessionLocal, get_setting, set_setting
from ...models import RolePermission
from ...permissions import PERMISSIONS
from ...services import UserError
from ..deps import need, need_fresh, redirect, render

router = APIRouter()

SETTING_KEYS = ("credit_limit", "gc_comment", "announce_channel_id", "announce_events")


@router.get("/settings", response_class=HTMLResponse)
async def settings_page(request: Request):
    need(request, "manage_roles")
    roles, error = [], ""
    try:
        roles = await discord_api.guild_roles()
    except Exception as exc:  # show the page anyway
        error = f"Could not load roles from Discord: {exc}"
    with SessionLocal() as s:
        granted = {(r.role_id, r.permission) for r in s.scalars(select(RolePermission)).all()}
        settings = {k: get_setting(s, k) for k in SETTING_KEYS}
    known = {r["id"] for r in roles}
    orphan = sorted({rid for rid, _ in granted if rid not in known})
    return render(request, "settings.html", roles=roles, granted=granted, PERMISSIONS=PERMISSIONS,
                  settings=settings, error=error, orphan=orphan)


@router.post("/settings/roles")
async def save_roles(request: Request):
    form = await request.form()
    await need_fresh(request, "manage_roles", str(form.get("csrf", "")))
    role_ids = [r for r in form.getlist("role_ids") if str(r).isdigit()]
    with SessionLocal() as s:
        for rp in s.scalars(select(RolePermission).where(RolePermission.role_id.in_(role_ids))).all():
            s.delete(rp)
        s.flush()
        for rid in role_ids:
            for perm in PERMISSIONS:
                if form.get(f"p_{rid}_{perm}"):
                    s.add(RolePermission(role_id=rid, permission=perm))
        s.commit()
    return redirect("/settings")


@router.post("/settings/general")
async def save_general(request: Request, csrf: str = Form(""), credit_limit_v: str = Form("2000000000"),
                       gc_comment: str = Form(""), announce_channel_id: str = Form(""),
                       announce_events: str = Form("")):
    await need_fresh(request, "manage_roles", csrf)
    if not credit_limit_v.isdigit() or int(credit_limit_v) <= 0:
        raise UserError("Credit limit must be a positive whole number.")
    if announce_channel_id and not announce_channel_id.isdigit():
        raise UserError("Channel ID must be a number (right-click the channel → Copy Channel ID).")
    with SessionLocal() as s:
        set_setting(s, "credit_limit", credit_limit_v)
        set_setting(s, "gc_comment", gc_comment.strip())
        set_setting(s, "announce_channel_id", announce_channel_id.strip())
        set_setting(s, "announce_events", "1" if announce_events else "0")
        s.commit()
    return redirect("/settings")
