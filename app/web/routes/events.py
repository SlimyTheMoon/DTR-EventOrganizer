"""Events: list, detail (delivery stats or bounty-event totals), create/edit."""
from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import func, select

from ...db import SessionLocal
from ...models import Bounty, Delivery, Event, utcnow
from ...services import UserError
from ..deps import current_user, need_fresh, parse_local, redirect, render

router = APIRouter()


@router.get("/events", response_class=HTMLResponse)
def events(request: Request):
    current_user(request)
    with SessionLocal() as s:
        rows = s.scalars(select(Event).order_by(Event.starts_at.desc())).all()
    return render(request, "events.html", rows=rows, now=utcnow(), event=None)


def _delivery_stats(s, e: Event) -> dict:
    recent = s.scalars(select(Delivery).where(Delivery.event_id == e.id)
                       .order_by(Delivery.created_at.desc()).limit(200)).all()
    for d in recent:
        _ = d.attachments
    return {
        "by_pilot": s.execute(select(Delivery.user_name, Delivery.commodity, func.sum(Delivery.amount), func.count())
                              .where(Delivery.event_id == e.id)
                              .group_by(Delivery.user_name, Delivery.commodity)
                              .order_by(func.sum(Delivery.amount).desc())).all(),
        "by_commodity": s.execute(select(Delivery.commodity, func.sum(Delivery.amount))
                                  .where(Delivery.event_id == e.id).group_by(Delivery.commodity)).all(),
        "total": int(s.scalar(select(func.sum(Delivery.amount)).where(Delivery.event_id == e.id)) or 0),
        "recent": recent,
    }


@router.get("/events/{event_id}", response_class=HTMLResponse)
def event_detail(request: Request, event_id: int):
    current_user(request)
    with SessionLocal() as s:
        e = s.get(Event, event_id)
        if e is None:
            raise UserError("Event not found.")
        ctx: dict = {"event": e, "now": utcnow()}
        if e.kind == "delivery":
            ctx.update(_delivery_stats(s, e))
        else:
            ctx["bounty_stats"] = s.execute(select(Bounty.status, func.count(), func.sum(Bounty.final_payout))
                                            .where(Bounty.event_id == e.id).group_by(Bounty.status)).all()
    return render(request, "event_detail.html", **ctx)


@router.post("/events/save")
async def save_event(request: Request, csrf: str = Form(""), event_id: str = Form(""),
                     name: str = Form(...), kind: str = Form(...), starts: str = Form(...),
                     ends: str = Form(...), mode: str = Form(""), value: str = Form("0"),
                     commodities: str = Form(""), target_amount: str = Form(""),
                     proof_required: str = Form(""), note: str = Form("")):
    u = await need_fresh(request, "manage_events", csrf)
    if kind not in ("bounty", "delivery"):
        raise UserError("Kind must be bounty or delivery.")
    start, end = parse_local(starts), parse_local(ends)
    if end <= start:
        raise UserError("The event must end after it starts.")
    try:
        val = float(value or 0)
        target = int(target_amount) if target_amount.strip() else None
    except ValueError:
        raise UserError("Value and target must be numbers.")
    if kind == "bounty" and (mode not in ("multiplier", "flat") or val <= 0):
        raise UserError("A bounty event needs a mode (multiplier or flat) and a value above 0.")
    with SessionLocal() as s:
        e = s.get(Event, int(event_id)) if event_id.isdigit() else None
        if e is None:
            e = Event(created_by=u["name"])
            s.add(e)
        e.name, e.kind, e.starts_at, e.ends_at = name.strip(), kind, start, end
        e.mode = mode if kind == "bounty" else None
        e.value = val if kind == "bounty" else 0
        e.commodities = commodities.strip() if kind == "delivery" else ""
        e.target_amount = target if kind == "delivery" else None
        e.proof_required = bool(proof_required)
        e.note = note.strip()
        s.commit()
        eid = e.id
    return redirect(f"/events/{eid}")
