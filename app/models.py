"""Database tables. Shared by the bot and the web UI."""
from datetime import datetime, timezone

from sqlalchemy import (BigInteger, Boolean, DateTime, Float, ForeignKey, Integer,
                        String, Text, UniqueConstraint)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def as_utc(dt: datetime | None) -> datetime | None:
    """SQLite hands datetimes back without tzinfo; everything is stored as UTC."""
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


class Base(DeclarativeBase):
    pass


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")


class RolePermission(Base):
    """Which Discord role grants which web/bot permission. Edited in the web UI."""
    __tablename__ = "role_permissions"
    role_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    permission: Mapped[str] = mapped_column(String(32), primary_key=True)


# --- payout tables (pre-filled from the DTR bounty calculator, editable in the web UI) ---

class Faction(Base):
    """'Enemy ID': faction of the ship destroyed."""
    __tablename__ = "factions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    label: Mapped[str] = mapped_column(String(120))
    short: Mapped[str] = mapped_column(String(40))
    value: Mapped[int] = mapped_column(BigInteger, default=0)
    sort: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class ShipClass(Base):
    """'Ship type': class of the ship destroyed."""
    __tablename__ = "ship_classes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    label: Mapped[str] = mapped_column(String(120))
    short: Mapped[str] = mapped_column(String(40))
    value: Mapped[int] = mapped_column(BigInteger, default=0)
    sort: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Affiliation(Base):
    """'Your ID': the in-game ID on the hunter's own ship."""
    __tablename__ = "affiliations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    label: Mapped[str] = mapped_column(String(120))
    short: Mapped[str] = mapped_column(String(40))
    value: Mapped[int] = mapped_column(BigInteger, default=0)
    sort: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class DamageBracket(Base):
    __tablename__ = "damage_brackets"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    min_pct: Mapped[int] = mapped_column(Integer)
    max_pct: Mapped[int] = mapped_column(Integer)
    mult: Mapped[float] = mapped_column(Float)


# --- events ---

class Event(Base):
    """kind='bounty': exceptional bounty (mode multiplier|flat, value).
    kind='delivery': members log deliveries into it with /delivery."""
    __tablename__ = "events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(16))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    mode: Mapped[str | None] = mapped_column(String(16), nullable=True)
    value: Mapped[float] = mapped_column(Float, default=0)
    commodities: Mapped[str] = mapped_column(Text, default="")  # one per line, empty = any
    target_amount: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    proof_required: Mapped[bool] = mapped_column(Boolean, default=False)
    note: Mapped[str] = mapped_column(Text, default="")
    announced: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[str] = mapped_column(String(64), default="")

    def commodity_list(self) -> list[str]:
        return [c.strip() for c in (self.commodities or "").splitlines() if c.strip()]

    def is_open(self, at: datetime) -> bool:
        return as_utc(self.starts_at) <= at < as_utc(self.ends_at)


# --- ships (auto-registered on first use, verified by officers) ---

class Ship(Base):
    """In Freelancer the character name is the ship name."""
    __tablename__ = "ships"
    __table_args__ = (UniqueConstraint("owner_id", "name_norm"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(32), index=True)
    owner_name: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(64))
    name_norm: Mapped[str] = mapped_column(String(64))
    affiliation_id: Mapped[int | None] = mapped_column(ForeignKey("affiliations.id"), nullable=True)
    verified_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    affiliation: Mapped[Affiliation | None] = relationship()
    attachments: Mapped[list["Attachment"]] = relationship(back_populates="ship")


def normalise_ship(name: str) -> str:
    return " ".join(name.split()).casefold()


# --- bounties ---

class Kill(Base):
    """One destroyed ship. Several pilots can hold shares (max 100 % in total)."""
    __tablename__ = "kills"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(16), unique=True, default="")
    victim: Mapped[str] = mapped_column(String(64))
    faction_id: Mapped[int] = mapped_column(ForeignKey("factions.id"))
    ship_class_id: Mapped[int] = mapped_column(ForeignKey("ship_classes.id"))
    created_by: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    faction: Mapped[Faction] = relationship()
    ship_class: Mapped[ShipClass] = relationship()
    bounties: Mapped[list["Bounty"]] = relationship(back_populates="kill")

    def share_used(self, exclude_id: int | None = None) -> int:
        return sum(b.damage_pct for b in self.bounties
                   if b.status != "rejected" and b.id != exclude_id)


class Bounty(Base):
    """One pilot's share of a kill, with a snapshot of every value used for the payout."""
    __tablename__ = "bounties"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kill_id: Mapped[int] = mapped_column(ForeignKey("kills.id"), index=True)
    user_id: Mapped[str] = mapped_column(String(32), index=True)
    user_name: Mapped[str] = mapped_column(String(64))
    ship_id: Mapped[int | None] = mapped_column(ForeignKey("ships.id"), nullable=True)
    ship_name: Mapped[str] = mapped_column(String(64))
    affiliation_id: Mapped[int] = mapped_column(ForeignKey("affiliations.id"))
    damage_pct: Mapped[int] = mapped_column(Integer)
    # snapshot
    enemy_value: Mapped[int] = mapped_column(BigInteger)
    class_value: Mapped[int] = mapped_column(BigInteger)
    aff_value: Mapped[int] = mapped_column(BigInteger)
    mult: Mapped[float] = mapped_column(Float)
    event_id: Mapped[int | None] = mapped_column(ForeignKey("events.id"), nullable=True)
    event_mode: Mapped[str | None] = mapped_column(String(16), nullable=True)
    event_value: Mapped[float] = mapped_column(Float, default=0)
    payout: Mapped[int] = mapped_column(BigInteger)          # calculated
    final_payout: Mapped[int] = mapped_column(BigInteger)    # = payout unless an officer overrides
    payee: Mapped[str] = mapped_column(String(64))           # character the credits go to
    proof_text: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    flags: Mapped[str] = mapped_column(Text, default="")     # comma separated
    month: Mapped[str] = mapped_column(String(7), index=True)  # YYYY-MM in APP_TIMEZONE
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    reviewed_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    review_note: Mapped[str] = mapped_column(Text, default="")

    kill: Mapped[Kill] = relationship(back_populates="bounties")
    affiliation: Mapped[Affiliation] = relationship()
    event: Mapped[Event | None] = relationship()
    attachments: Mapped[list["Attachment"]] = relationship(back_populates="bounty")

    def flag_list(self) -> list[str]:
        return [f for f in self.flags.split(",") if f]


# --- deliveries (event statistics only, never paid) ---

class Delivery(Base):
    __tablename__ = "deliveries"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id"), index=True)
    user_id: Mapped[str] = mapped_column(String(32), index=True)
    user_name: Mapped[str] = mapped_column(String(64))
    ship_name: Mapped[str] = mapped_column(String(64))
    commodity: Mapped[str] = mapped_column(String(64))
    amount: Mapped[int] = mapped_column(BigInteger)
    proof_text: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    event: Mapped[Event] = relationship()
    attachments: Mapped[list["Attachment"]] = relationship(back_populates="delivery")


class Attachment(Base):
    """A screenshot the bot downloaded. The file lives in MEDIA_DIR, only its path is stored."""
    __tablename__ = "attachments"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    bounty_id: Mapped[int | None] = mapped_column(ForeignKey("bounties.id"), nullable=True)
    delivery_id: Mapped[int | None] = mapped_column(ForeignKey("deliveries.id"), nullable=True)
    ship_id: Mapped[int | None] = mapped_column(ForeignKey("ships.id"), nullable=True)
    kind: Mapped[str] = mapped_column(String(16), default="proof")  # proof | id_proof
    path: Mapped[str] = mapped_column(String(255))
    sha256: Mapped[str] = mapped_column(String(64))
    mime: Mapped[str] = mapped_column(String(64))
    size: Mapped[int] = mapped_column(Integer)
    original_name: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    bounty: Mapped[Bounty | None] = relationship(back_populates="attachments")
    delivery: Mapped[Delivery | None] = relationship(back_populates="attachments")
    ship: Mapped[Ship | None] = relationship(back_populates="attachments")


class PayoutRecord(Base):
    """Officer ticked 'paid' for a payee/month. Late approvals show up as a remainder."""
    __tablename__ = "payouts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    month: Mapped[str] = mapped_column(String(7), index=True)
    payee: Mapped[str] = mapped_column(String(64))
    amount: Mapped[int] = mapped_column(BigInteger)
    paid_by: Mapped[str] = mapped_column(String(64))
    paid_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    note: Mapped[str] = mapped_column(Text, default="")
