"""Engine, sessions, schema creation and the default data."""
import os
import time
from datetime import datetime

from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session, sessionmaker

from . import config
from .models import (Affiliation, Base, DamageBracket, Event, Faction, Setting, ShipClass,
                     as_utc, utcnow)
from .payout import Bracket

_connect_args = {}
if config.DATABASE_URL.startswith("sqlite"):
    _connect_args = {"check_same_thread": False}
    path = config.DATABASE_URL.split("///", 1)[-1]
    if path and path != ":memory:":
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)

engine = create_engine(config.DATABASE_URL, pool_pre_ping=True, connect_args=_connect_args)
SessionLocal = sessionmaker(engine, expire_on_commit=False)

# Values from the Deterrence bounty calculator (deterrence.undertonebg.chatgpt.site/freelancer/bounties)
DEFAULT_FACTIONS = [
    ("Phoenix / Zoner (pirate transports — military must leave or be destroyed)", "Phoenix/Zoner", 150000),
    ("Militant Zoners", "Militant Zoners", 112500),
    ("Nomads", "Nomads", 80000),
    ("The Wild", "The Wild", 80000),
    ("Red Hessians", "Hessians", 60000),
    ("Outcasts", "Outcasts", 60000),
    ("The Bounty Hunter Guild", "The Bounty Hunter Guild", 60000),
    ("The Core", "The Core", 60000),
    ("Mollys", "Mollys", 60000),
    ("Coalition", "Coalition", 30000),
    ("Rheinland military or police", "Rheinland", 30000),
    ("Bretonian armed forces or police", "Bretonia", 30000),
    ("Kusari navy or police", "Kusari", 30000),
    ("Golden Chrysanthemums", "Chrysanthemums", 25000),
    ("Blood Dragons", "Blood Dragons", 25000),
    ("Gas Miners Guild", "Gas Miners", 25000),
    ("House corporations hostile to Corsairs (Piracy)", "Housecorp", 20000),
    ("None / unlisted", "None", 0),
]
DEFAULT_CLASSES = [
    ("Light (Fighters & Bombers)", "Light", 10000),
    ("Sub-capital (Gunboats & Frigates)", "Sub-capital", 25000),
    ("Capital (Cruisers, Battlecruisers, Battleships)", "Capital", 40000),
    ("Unknown / not listed", "Unknown", 0),
]
DEFAULT_AFFILIATIONS = [
    ("DTR", "DTR", 50000),
    ("Corsair Naval Independent Pilot", "Corsair Pilot", 20000),
    ("None / other", "None", 0),
]
DEFAULT_SETTINGS = {
    "credit_limit": "2000000000",       # max credits per in-game transfer
    "gc_comment": "DTR Bounties",       # text after the amount in /gc lines
    "announce_channel_id": "",          # empty = bot never posts on its own
    "announce_events": "0",
}


def seed(s: Session) -> None:
    if not s.scalar(select(Faction.id).limit(1)):
        s.add_all(Faction(label=l, short=sh, value=v, sort=i) for i, (l, sh, v) in enumerate(DEFAULT_FACTIONS))
    if not s.scalar(select(ShipClass.id).limit(1)):
        s.add_all(ShipClass(label=l, short=sh, value=v, sort=i) for i, (l, sh, v) in enumerate(DEFAULT_CLASSES))
    if not s.scalar(select(Affiliation.id).limit(1)):
        s.add_all(Affiliation(label=l, short=sh, value=v, sort=i) for i, (l, sh, v) in enumerate(DEFAULT_AFFILIATIONS))
    if not s.scalar(select(DamageBracket.id).limit(1)):
        s.add_all([DamageBracket(min_pct=10, max_pct=25, mult=0.25), DamageBracket(min_pct=26, max_pct=50, mult=0.5),
                   DamageBracket(min_pct=51, max_pct=90, mult=0.75), DamageBracket(min_pct=91, max_pct=100, mult=1.0)])
    for k, v in DEFAULT_SETTINGS.items():
        if s.get(Setting, k) is None:
            s.add(Setting(key=k, value=v))
    s.commit()


def init_db() -> None:
    """Called by the web container only, so two processes never seed at once."""
    Base.metadata.create_all(engine)
    with SessionLocal() as s:
        seed(s)


def wait_for_db(timeout: int = 120) -> None:
    """The bot waits until the web container has created and seeded the schema."""
    deadline = time.time() + timeout
    while True:
        try:
            with SessionLocal() as s:
                if s.execute(text("SELECT count(*) FROM settings")).scalar():
                    return
        except Exception:
            pass
        if time.time() > deadline:
            raise RuntimeError("database schema not ready — is the web container running?")
        time.sleep(2)


# --- small shared helpers ---

def get_setting(s: Session, key: str) -> str:
    row = s.get(Setting, key)
    return row.value if row else DEFAULT_SETTINGS.get(key, "")


def set_setting(s: Session, key: str, value: str) -> None:
    row = s.get(Setting, key)
    if row:
        row.value = value
    else:
        s.add(Setting(key=key, value=value))


def credit_limit(s: Session) -> int:
    try:
        return int(get_setting(s, "credit_limit"))
    except ValueError:
        return 2_000_000_000


def brackets(s: Session) -> list[Bracket]:
    rows = s.scalars(select(DamageBracket).order_by(DamageBracket.min_pct)).all()
    return [Bracket(r.min_pct, r.max_pct, r.mult) for r in rows]


def open_events(s: Session, kind: str, at: datetime | None = None) -> list[Event]:
    at = at or utcnow()
    rows = s.scalars(select(Event).where(Event.kind == kind).order_by(Event.starts_at.desc())).all()
    return [e for e in rows if e.is_open(at)]


def active_bounty_event(s: Session, at: datetime | None = None) -> Event | None:
    """The most recently started open bounty event with a usable value."""
    for e in open_events(s, "bounty", at):
        if e.mode in ("multiplier", "flat") and (e.value or 0) > 0:
            return e
    return None


def local_month(dt: datetime) -> str:
    return as_utc(dt).astimezone(config.TIMEZONE).strftime("%Y-%m")
