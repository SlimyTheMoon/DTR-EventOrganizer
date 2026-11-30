"""Payout tables (Enemy ID, Ship type, Your ID) and damage brackets."""
from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import select

from ...db import SessionLocal
from ...models import Affiliation, DamageBracket, Faction, ShipClass
from ...services import UserError
from ..deps import current_user, need_fresh, redirect, render

router = APIRouter()

TABLES = {"factions": Faction, "classes": ShipClass, "affiliations": Affiliation}


@router.get("/tables", response_class=HTMLResponse)
def tables(request: Request):
    current_user(request)
    with SessionLocal() as s:
        data = {k: s.scalars(select(m).order_by(m.sort, m.id)).all() for k, m in TABLES.items()}
        brs = s.scalars(select(DamageBracket).order_by(DamageBracket.min_pct)).all()
    return render(request, "tables.html", data=data, brackets=brs)


# Own path, so the generic /tables/{kind}/save route can never swallow it.
@router.post("/brackets/save")
async def save_bracket(request: Request, csrf: str = Form(""), row_id: str = Form(""),
                       min_pct: int = Form(...), max_pct: int = Form(...), mult: float = Form(...)):
    await need_fresh(request, "manage_tables", csrf)
    if not (0 <= min_pct <= max_pct <= 100) or mult < 0:
        raise UserError("Brackets need 0 ≤ min ≤ max ≤ 100 and a multiplier ≥ 0.")
    with SessionLocal() as s:
        row = s.get(DamageBracket, int(row_id)) if row_id.isdigit() else None
        if row is None:
            row = DamageBracket()
            s.add(row)
        row.min_pct, row.max_pct, row.mult = min_pct, max_pct, mult
        s.flush()
        others = s.scalars(select(DamageBracket).where(DamageBracket.id != row.id)).all()
        if any(o.min_pct <= max_pct and min_pct <= o.max_pct for o in others):
            s.rollback()
            raise UserError("Brackets must not overlap.")
        s.commit()
    return redirect("/tables")


@router.post("/tables/{kind}/save")
async def save_table_row(request: Request, kind: str, csrf: str = Form(""), row_id: str = Form(""),
                         label: str = Form(...), short: str = Form(...), value: int = Form(...),
                         sort: int = Form(0), active: str = Form("")):
    await need_fresh(request, "manage_tables", csrf)
    model = TABLES.get(kind)
    if model is None:
        raise UserError("Unknown table.")
    if value < 0:
        raise UserError("Value cannot be negative.")
    with SessionLocal() as s:
        row = s.get(model, int(row_id)) if row_id.isdigit() else None
        if row is None:
            row = model()
            s.add(row)
        row.label, row.short, row.value, row.sort, row.active = label.strip(), short.strip(), value, sort, bool(active)
        s.commit()
    return redirect("/tables")
