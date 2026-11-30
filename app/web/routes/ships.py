"""Ship registry: officers verify the in-game ID ('Your ID') of members' ships."""
from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import func, select

from ...db import SessionLocal
from ...models import Affiliation, Attachment, Bounty, Ship, utcnow
from ...services import UserError
from ..deps import current_user, need_fresh, redirect, render

router = APIRouter()


@router.get("/ships", response_class=HTMLResponse)
def ships(request: Request, show: str = "unverified"):
    current_user(request)
    with SessionLocal() as s:
        q = select(Ship).order_by(Ship.created_at.desc())
        if show != "all":
            q = q.where(Ship.verified_at.is_(None))
        rows = s.scalars(q.limit(500)).all()
        info = {}
        for sh in rows:
            id_proofs = s.scalars(select(Attachment).where(Attachment.ship_id == sh.id,
                                                           Attachment.kind == "id_proof")
                                  .order_by(Attachment.created_at.desc()).limit(3)).all()
            used = s.execute(select(Bounty.affiliation_id, func.count()).where(Bounty.ship_id == sh.id)
                             .group_by(Bounty.affiliation_id)).all()
            info[sh.id] = {"id_proofs": id_proofs, "used": used}
            _ = sh.affiliation
        affs = s.scalars(select(Affiliation).order_by(Affiliation.sort)).all()
    return render(request, "ships.html", rows=rows, info=info, affs={a.id: a for a in affs},
                  aff_list=affs, show=show)


@router.post("/ships/{ship_id}/verify")
async def verify_ship(request: Request, ship_id: int, csrf: str = Form(""),
                      affiliation_id: int = Form(...), action: str = Form("verify")):
    u = await need_fresh(request, "verify_ships", csrf)
    with SessionLocal() as s:
        sh = s.get(Ship, ship_id)
        if sh is None:
            raise UserError("Ship not found.")
        if action == "unverify":
            sh.verified_at, sh.verified_by = None, None
        else:
            sh.affiliation_id, sh.verified_at, sh.verified_by = affiliation_id, utcnow(), u["name"]
        s.commit()
    return redirect("/ships")
