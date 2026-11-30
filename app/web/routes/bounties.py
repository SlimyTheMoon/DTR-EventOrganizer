"""Bounty list and the approval queue (approve / reject / reopen, override with reason)."""
from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import select

from ...db import SessionLocal
from ...models import Bounty, Kill, utcnow
from ...services import UserError
from ..deps import back, current_user, month_param, need_fresh, render

router = APIRouter()


@router.get("/bounties", response_class=HTMLResponse)
def bounties(request: Request, month: str | None = None, status: str = "", kill: str = ""):
    current_user(request)
    with SessionLocal() as s:
        q = select(Bounty).join(Kill).order_by(Bounty.created_at.desc())
        if kill:
            q = q.where(Kill.code == kill.upper())
        else:
            month = month_param(month)
            q = q.where(Bounty.month == month)
        if status in ("pending", "approved", "rejected"):
            q = q.where(Bounty.status == status)
        rows = s.scalars(q.limit(500)).all()
        for b in rows:  # load relationships while the session is open
            _ = (b.kill.faction, b.kill.ship_class, b.affiliation, b.attachments, b.event, b.kill.bounties)
    return render(request, "bounties.html", rows=rows, month=month, status=status, kill=kill)


def _parse_override(override: str, note: str) -> int | None:
    if not override.strip():
        return None
    if not note.strip():
        raise UserError("An override needs a reason in the note.")
    try:
        amount = int(override.replace(",", "").replace(".", "").strip())
    except ValueError:
        raise UserError("Override must be a whole number of credits.")
    if amount < 0:
        raise UserError("Override cannot be negative.")
    return amount


@router.post("/bounties/{bounty_id}/review")
async def review(request: Request, bounty_id: int, csrf: str = Form(""), action: str = Form(...),
                 override: str = Form(""), note: str = Form(""), next: str = Form("")):
    u = await need_fresh(request, "approve_bounties", csrf)
    with SessionLocal() as s:
        b = s.get(Bounty, bounty_id)
        if b is None:
            raise UserError("Bounty not found.")
        if action == "approve":
            amount = _parse_override(override, note)
            b.status, b.final_payout = "approved", b.payout if amount is None else amount
        elif action == "reject":
            b.status = "rejected"
        elif action == "reopen":
            b.status, b.final_payout = "pending", b.payout
        else:
            raise UserError("Unknown action.")
        b.reviewed_by, b.reviewed_at, b.review_note = u["name"], utcnow(), note.strip()
        month = b.month
        s.commit()
    return back(next, f"/bounties?month={month}")
