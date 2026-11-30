"""Shared web plumbing: templates, login/permission checks, CSRF, small form helpers.

Every page module in app/web/routes imports from here; nothing here imports a page.
"""
import secrets
import time
from datetime import datetime, timezone
from pathlib import Path

from fastapi import Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from .. import config, discord_api
from ..db import SessionLocal, local_month
from ..models import as_utc, utcnow
from ..payout import fmt_cr, fmt_k
from ..permissions import perms_for
from ..services import FLAG_TEXT, UserError

templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))


def _local(dt: datetime | None, fmt: str = "%Y-%m-%d %H:%M") -> str:
    return as_utc(dt).astimezone(config.TIMEZONE).strftime(fmt) if dt else ""


templates.env.filters["cr"] = fmt_cr
templates.env.filters["k"] = fmt_k
templates.env.filters["local"] = _local
templates.env.globals["FLAG_TEXT"] = FLAG_TEXT


class LoginRequired(Exception):
    pass


class Forbidden(Exception):
    pass


# ---------- who is logged in, and what may they do ----------

def current_user(request: Request) -> dict:
    u = request.session.get("user")
    if not u or u.get("exp", 0) < time.time():
        request.session.clear()
        raise LoginRequired()
    return u


def need(request: Request, perm: str) -> dict:
    u = current_user(request)
    if perm not in u["perms"]:
        raise Forbidden(perm)
    return u


def start_session(request: Request, user_id: str, name: str, roles: list[str]) -> None:
    with SessionLocal() as s:
        perms = perms_for(s, user_id, roles)
    request.session.clear()
    request.session["user"] = {"id": user_id, "name": name, "roles": roles, "perms": sorted(perms),
                               "exp": time.time() + config.SESSION_HOURS * 3600}


def csrf_token(request: Request) -> str:
    tok = request.session.get("csrf")
    if not tok:
        tok = request.session["csrf"] = secrets.token_urlsafe(32)
    return tok


async def need_fresh(request: Request, perm: str, csrf: str) -> dict:
    """For every change: CSRF check + roles re-read from Discord, so removed roles lose access at once."""
    if not csrf or not secrets.compare_digest(csrf, request.session.get("csrf", "")):
        raise UserError("Form expired — reload the page and try again.")
    u = current_user(request)
    roles = await discord_api.bot_member_roles(u["id"])
    if roles is None:
        request.session.clear()
        raise LoginRequired()
    with SessionLocal() as s:
        u["perms"] = sorted(perms_for(s, u["id"], roles))
    u["roles"] = roles
    request.session["user"] = u
    if perm not in u["perms"]:
        raise Forbidden(perm)
    return u


# ---------- responses ----------

def render(request: Request, name: str, **ctx) -> HTMLResponse:
    u = current_user(request)
    return templates.TemplateResponse(request, name, {
        "user": u, "perms": set(u["perms"]), "csrf": csrf_token(request), **ctx})


def back(next_url: str, default: str) -> RedirectResponse:
    target = next_url if next_url.startswith("/") and not next_url.startswith("//") else default
    return RedirectResponse(target, status_code=303)


def redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


# ---------- form/query parsing ----------

def parse_local(value: str) -> datetime:
    try:
        return datetime.fromisoformat(value).replace(tzinfo=config.TIMEZONE).astimezone(timezone.utc)
    except ValueError:
        raise UserError(f"Invalid date/time: {value!r}")


def month_param(month: str | None) -> str:
    if month:
        try:
            datetime.strptime(month, "%Y-%m")
            return month
        except ValueError:
            pass
    return local_month(utcnow())


def months_back(month: str, n: int) -> list[str]:
    y, m = map(int, month.split("-"))
    out = []
    for _ in range(n):
        out.append(f"{y:04d}-{m:02d}")
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return out[::-1]
