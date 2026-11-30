"""Statistics page: monthly totals, last 12 months, top hunters, factions, events."""
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import func, select

from ...db import SessionLocal
from ...models import Bounty, Event, Faction, Kill, as_utc, utcnow
from ..deps import current_user, month_param, months_back, render

router = APIRouter()


@router.get("/", response_class=HTMLResponse)
def dashboard(request: Request, month: str | None = None):
    current_user(request)
    month = month_param(month)
    months = months_back(month, 12)
    with SessionLocal() as s:
        agg = s.execute(select(Bounty.month, Bounty.status, func.sum(Bounty.final_payout), func.count())
                        .where(Bounty.month.in_(months)).group_by(Bounty.month, Bounty.status)).all()
        series = {m: {"approved": 0, "pending": 0, "count": 0} for m in months}
        for m, st, total, cnt in agg:
            if st in ("approved", "pending"):
                series[m][st] = int(total or 0)
                series[m]["count"] += cnt
        top = s.execute(select(Bounty.user_name, func.count(), func.sum(Bounty.final_payout))
                        .where(Bounty.month == month, Bounty.status != "rejected")
                        .group_by(Bounty.user_name).order_by(func.sum(Bounty.final_payout).desc())
                        .limit(10)).all()
        by_faction = s.execute(select(Faction.short, func.count())
                               .join(Kill, Kill.faction_id == Faction.id)
                               .join(Bounty, Bounty.kill_id == Kill.id)
                               .where(Bounty.month == month, Bounty.status != "rejected")
                               .group_by(Faction.short).order_by(func.count().desc())).all()
        pending = s.scalar(select(func.count()).select_from(Bounty).where(Bounty.status == "pending"))
        now = utcnow()
        events = [e for e in s.scalars(select(Event).order_by(Event.starts_at.desc()).limit(50)).all()
                  if as_utc(e.ends_at) > now]
    peak = max([v["approved"] + v["pending"] for v in series.values()] + [1])
    return render(request, "dashboard.html", month=month, series=series, peak=peak, top=top,
                  by_faction=by_faction, pending=pending, events=events, now=now)
