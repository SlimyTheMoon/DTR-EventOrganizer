"""Month-end payouts: approved totals per payee, /gc lines split at the credit limit, mark paid, CSV."""
import csv
import io

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, Response
from sqlalchemy import func, select

from ...db import SessionLocal, credit_limit, get_setting
from ...models import Bounty, PayoutRecord
from ...payout import gc_lines
from ...services import UserError
from ..deps import current_user, month_param, need_fresh, redirect, render

router = APIRouter()


def payout_rows(s, month: str) -> list[dict]:
    due = s.execute(select(Bounty.payee, func.count(), func.sum(Bounty.final_payout))
                    .where(Bounty.month == month, Bounty.status == "approved")
                    .group_by(Bounty.payee)).all()
    paid = dict(s.execute(select(PayoutRecord.payee, func.sum(PayoutRecord.amount))
                          .where(PayoutRecord.month == month).group_by(PayoutRecord.payee)).all())
    limit, comment = credit_limit(s), get_setting(s, "gc_comment")
    rows = []
    for payee, cnt, total in sorted(due, key=lambda r: -(r[2] or 0)):
        total, done = int(total or 0), int(paid.get(payee) or 0)
        remaining = max(total - done, 0)
        rows.append({"payee": payee, "count": cnt, "due": total, "paid": done, "remaining": remaining,
                     "gc": gc_lines(payee, remaining, limit, comment)})
    return rows


@router.get("/payouts", response_class=HTMLResponse)
def payouts(request: Request, month: str | None = None):
    current_user(request)
    month = month_param(month)
    with SessionLocal() as s:
        rows = payout_rows(s, month)
        pending = s.execute(select(func.count(), func.sum(Bounty.final_payout))
                            .where(Bounty.month == month, Bounty.status == "pending")).one()
        history = s.scalars(select(PayoutRecord).where(PayoutRecord.month == month)
                            .order_by(PayoutRecord.paid_at.desc())).all()
        limit = credit_limit(s)
    return render(request, "payouts.html", month=month, rows=rows, pending=pending,
                  history=history, limit=limit)


@router.get("/payouts.csv")
def payouts_csv(request: Request, month: str | None = None):
    current_user(request)
    month = month_param(month)
    with SessionLocal() as s:
        rows = payout_rows(s, month)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["month", "payee", "bounties", "due", "paid", "remaining"])
    for r in rows:
        w.writerow([month, r["payee"], r["count"], r["due"], r["paid"], r["remaining"]])
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="payouts-{month}.csv"'})


@router.post("/payouts/mark")
async def mark_paid(request: Request, csrf: str = Form(""), month: str = Form(...),
                    payee: str = Form(...), amount: int = Form(...), note: str = Form("")):
    u = await need_fresh(request, "mark_paid", csrf)
    if amount <= 0:
        raise UserError("Amount must be positive.")
    month = month_param(month)
    with SessionLocal() as s:
        s.add(PayoutRecord(month=month, payee=payee, amount=amount, paid_by=u["name"], note=note.strip()))
        s.commit()
    return redirect(f"/payouts?month={month}")
