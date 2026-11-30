"""DTR web UI: creates the app and mounts one router per page (app/web/routes/).

Run: uvicorn app.web.main:app
"""
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from starlette.middleware.sessions import SessionMiddleware

from .. import config
from ..db import init_db
from ..services import UserError
from .deps import Forbidden, LoginRequired, templates
from .routes import auth, bounties, dashboard, events, media, payouts, settings, ships, tables


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if len(config.SESSION_SECRET) < 32:
        raise RuntimeError("SESSION_SECRET must be set to at least 32 random characters")
    init_db()
    yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(SessionMiddleware, secret_key=config.SESSION_SECRET or "x" * 32,
                   session_cookie="dtr_session", max_age=config.SESSION_HOURS * 3600,
                   same_site="lax", https_only=config.PUBLIC_URL.startswith("https://"))

for module in (auth, dashboard, bounties, payouts, events, ships, tables, settings, media):
    app.include_router(module.router)


@app.exception_handler(LoginRequired)
async def _login_required(request: Request, _exc):
    return templates.TemplateResponse(request, "login.html", {"user": None}, status_code=401)


@app.exception_handler(Forbidden)
async def _forbidden(request: Request, exc):
    return templates.TemplateResponse(request, "error.html", {"user": request.session.get("user"),
        "message": f"You need the '{exc}' permission for this."}, status_code=403)


@app.exception_handler(UserError)
async def _user_error(request: Request, exc):
    return templates.TemplateResponse(request, "error.html", {"user": request.session.get("user"),
        "message": str(exc)}, status_code=400)
