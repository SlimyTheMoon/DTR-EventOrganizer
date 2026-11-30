"""What the slash commands do, without Discord, so it can be tested directly."""
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import config
from .db import active_bounty_event, brackets, local_month, open_events
from .models import (Affiliation, Attachment, Bounty, Delivery, Event, Faction, Kill, Ship,
                     ShipClass, as_utc, normalise_ship, utcnow)
from .payout import compute, formula_text, is_bracket_edge


class UserError(ValueError):
    """A message the member should see as-is."""


@dataclass
class BountyResult:
    bounty: Bounty
    kill: Kill
    formula: str
    remaining_pct: int
    warnings: list[str] = field(default_factory=list)


FLAG_TEXT = {
    "ship_unverified": "Ship not verified by an officer yet",
    "id_changed": "ID differs from the verified ID of this ship",
    "bracket_edge": "Damage is right at a bracket edge",
    "over_x1": "All shares of this kill together pay more than ×1",
}


def resolve_choice(s: Session, model, raw: str | None, what: str) -> int | None:
    """Accepts a picked autocomplete value (the row id) or typed text such as 'DTR',
    'Phoenix' or 'Battleship'. Matches short name / label exactly, then by prefix,
    then by substring; refuses unknown or ambiguous text instead of guessing."""
    if raw is None or not str(raw).strip():
        return None
    raw = str(raw).strip()
    rows = s.scalars(select(model).where(model.active.is_(True))).all()
    if raw.isdigit() and any(r.id == int(raw) for r in rows):
        return int(raw)
    q = raw.casefold()
    for test in (lambda r: q in (r.short.casefold(), r.label.casefold()),
                 lambda r: r.short.casefold().startswith(q) or r.label.casefold().startswith(q),
                 lambda r: q in r.short.casefold() or q in r.label.casefold()):
        hits = [r for r in rows if test(r)]
        if len(hits) == 1:
            return hits[0].id
        if len(hits) > 1:
            names = ", ".join(r.short for r in hits[:6])
            raise UserError(f"`{raw}` matches several {what} entries ({names}) — pick one from the list.")
    raise UserError(f"Unknown {what} `{raw}` — pick one from the list.")


def get_or_create_ship(s: Session, owner_id: str, owner_name: str, name: str) -> Ship:
    name = " ".join(name.split())
    ship = s.scalar(select(Ship).where(Ship.owner_id == owner_id, Ship.name_norm == normalise_ship(name)))
    if ship is None:
        ship = Ship(owner_id=owner_id, owner_name=owner_name, name=name, name_norm=normalise_ship(name))
        s.add(ship)
        s.flush()
    return ship


def log_bounty(s: Session, *, user_id: str, user_name: str, ship_name: str, damage: int,
               victim: str | None = None, faction_id: int | None = None,
               class_id: int | None = None, affiliation_id: int | None = None,
               kill_code: str | None = None, payee: str | None = None, proof_text: str = "",
               proofs: list[dict] = (), id_proofs: list[dict] = (),
               now: datetime | None = None) -> BountyResult:
    now = now or utcnow()
    if not proofs and not proof_text.strip():
        raise UserError("Add proof: attach a screenshot (`proof`) or paste a link/log (`proof_text`).")

    ship = get_or_create_ship(s, user_id, user_name, ship_name)

    # Your ID comes from the in-game ID on your own ship.
    aff = s.get(Affiliation, affiliation_id) if affiliation_id else ship.affiliation
    if aff is None:
        raise UserError(f"First log with **{ship.name}**: set `id` to the ID on this ship.")
    flags: list[str] = []
    if ship.verified_at is None:
        flags.append("ship_unverified")
        ship.affiliation_id = aff.id
    elif ship.affiliation_id != aff.id:
        flags.append("id_changed")

    # Join an existing kill or create a new one.
    if kill_code:
        kill = s.scalar(select(Kill).where(func.upper(Kill.code) == kill_code.strip().upper()))
        if kill is None:
            raise UserError(f"Kill `{kill_code}` not found.")
        if any(b.user_id == user_id and b.status != "rejected" for b in kill.bounties):
            raise UserError(f"You already have a share on `{kill.code}`. Use /undo and log again to change it.")
    else:
        if not (victim and faction_id and class_id):
            raise UserError("New kill: `victim`, `faction` and `class` are required "
                            "(or use `kill:` to add your share to a teammate's kill).")
        faction, ship_class = s.get(Faction, faction_id), s.get(ShipClass, class_id)
        if faction is None or ship_class is None:
            raise UserError("Pick faction and class from the list.")
        kill = Kill(victim=victim.strip(), faction_id=faction.id, ship_class_id=ship_class.id,
                    created_by=user_id, created_at=now)
        s.add(kill)
        s.flush()
        kill.code = f"K-{kill.id:04d}"

    used = kill.share_used()
    if used + damage > 100:
        raise UserError(f"`{kill.code}` only has {100 - used}% left — you entered {damage}%.")

    brs = brackets(s)
    event = active_bounty_event(s, now)
    payout, mult, pct = compute(kill.faction.value, kill.ship_class.value, aff.value, damage, brs,
                                event.mode if event else None, event.value if event else 0)
    if is_bracket_edge(pct, brs):
        flags.append("bracket_edge")

    bounty = Bounty(
        kill=kill, user_id=user_id, user_name=user_name, ship_id=ship.id, ship_name=ship.name,
        affiliation_id=aff.id, damage_pct=pct,
        enemy_value=kill.faction.value, class_value=kill.ship_class.value, aff_value=aff.value,
        mult=mult, event_id=event.id if event else None, event_mode=event.mode if event else None,
        event_value=event.value if event else 0, payout=payout, final_payout=payout,
        payee=(payee or ship.name).strip(), proof_text=proof_text.strip(), flags=",".join(flags),
        month=local_month(now), created_at=now,
    )
    s.add(bounty)
    s.flush()

    total_mult = sum(b.mult for b in kill.bounties if b.status != "rejected")
    if total_mult > 1:
        for b in kill.bounties:
            if b.status != "rejected" and "over_x1" not in b.flag_list():
                b.flags = ",".join(b.flag_list() + ["over_x1"])

    for p in proofs:
        s.add(Attachment(bounty_id=bounty.id, kind="proof", **p))
    for p in id_proofs:
        s.add(Attachment(bounty_id=bounty.id, ship_id=ship.id, kind="id_proof", **p))

    formula = formula_text(kill.faction.value, kill.faction.short, kill.ship_class.value,
                           kill.ship_class.short, aff.value, aff.short, mult, pct, payout,
                           bounty.event_mode, bounty.event_value, event.name if event else "")
    s.commit()
    return BountyResult(bounty, kill, formula, 100 - used - pct,
                        [FLAG_TEXT[f] for f in bounty.flag_list() if f in FLAG_TEXT])


def log_delivery(s: Session, *, user_id: str, user_name: str, event_id: int, ship_name: str,
                 commodity: str, amount: int, proof_text: str = "", proofs: list[dict] = (),
                 now: datetime | None = None) -> Delivery:
    now = now or utcnow()
    event = s.get(Event, event_id)
    if event is None or event.kind != "delivery" or not event.is_open(now):
        raise UserError("That delivery event is not open. Pick one from the list.")
    allowed = event.commodity_list()
    if allowed:
        match = next((c for c in allowed if c.casefold() == commodity.strip().casefold()), None)
        if match is None:
            raise UserError(f"**{event.name}** only counts: {', '.join(allowed)}.")
        commodity = match
    if amount <= 0:
        raise UserError("Amount must be positive.")
    if event.proof_required and not proofs and not proof_text.strip():
        raise UserError(f"**{event.name}** requires proof (screenshot or link).")
    d = Delivery(event_id=event.id, user_id=user_id, user_name=user_name,
                 ship_name=" ".join(ship_name.split()), commodity=commodity.strip(),
                 amount=amount, proof_text=proof_text.strip(), created_at=now)
    s.add(d)
    s.flush()
    for p in proofs:
        s.add(Attachment(delivery_id=d.id, kind="proof", **p))
    s.commit()
    return d


def undo_last(s: Session, user_id: str, now: datetime | None = None) -> str:
    """Deletes the member's newest pending bounty or delivery from the last UNDO_MINUTES."""
    now = now or utcnow()
    since = now - timedelta(minutes=config.UNDO_MINUTES)
    b = s.scalar(select(Bounty).where(Bounty.user_id == user_id, Bounty.status == "pending")
                 .order_by(Bounty.created_at.desc()).limit(1))
    d = s.scalar(select(Delivery).where(Delivery.user_id == user_id)
                 .order_by(Delivery.created_at.desc()).limit(1))
    candidates = [x for x in (b, d) if x is not None and as_utc(x.created_at) >= since]
    if not candidates:
        raise UserError(f"Nothing to undo from the last {config.UNDO_MINUTES} minutes.")
    entry = max(candidates, key=lambda x: as_utc(x.created_at))
    for a in list(entry.attachments):
        s.delete(a)
    if isinstance(entry, Bounty):
        kill = entry.kill
        label = f"your share of `{kill.code}` ({entry.damage_pct}%)"
        s.delete(entry)
        s.flush()
        if not kill.bounties:
            s.delete(kill)
    else:
        label = f"delivery of {entry.amount:,} {entry.commodity}"
        s.delete(entry)
    s.commit()
    return label


def open_delivery_events(s: Session) -> list[Event]:
    return open_events(s, "delivery")
