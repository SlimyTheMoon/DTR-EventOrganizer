"""DTR Discord bot.

Minimal footprint: slash commands only, no message-content intent, no member intent.
Replies go only to the person who ran the command (ephemeral). The bot posts on its own
only if event announcements are switched on in the web UI.

Run: python -m app.bot
"""
import asyncio
import io
import logging
from datetime import date, datetime

import discord
from discord import app_commands
from discord.ext import tasks
from sqlalchemy import select

from . import config
from .claims import discord_claim
from .db import SessionLocal, get_setting, local_month, wait_for_db
from .models import (Affiliation, Bounty, Event, Faction, Kill, Ship, ShipClass, as_utc,
                     normalise_ship, utcnow)
from .payout import fmt_cr
from .services import (UserError, log_bounty, log_delivery, open_delivery_events, resolve_choice,
                       undo_last)
from .storage import UploadError, save_bytes

log = logging.getLogger("dtr.bot")

intents = discord.Intents.none()
intents.guilds = True  # needed to resolve the guild/channels; nothing else


class DTRBot(discord.Client):
    def __init__(self) -> None:
        super().__init__(intents=intents, allowed_mentions=discord.AllowedMentions.none())
        self.tree = app_commands.CommandTree(self)

    async def setup_hook(self) -> None:
        await asyncio.to_thread(wait_for_db)
        guild = discord.Object(id=config.GUILD_ID)
        self.tree.copy_global_to(guild=guild)
        await self.tree.sync(guild=guild)
        announcer.start()
        log.info("commands synced to guild %s", config.GUILD_ID)


bot = DTRBot()
tree = bot.tree


# ---------- helpers ----------

async def download(att: discord.Attachment | None) -> list[dict]:
    if att is None:
        return []
    if att.size > config.MAX_UPLOAD_MB * 1024 * 1024:
        raise UploadError(f"'{att.filename}' is larger than {config.MAX_UPLOAD_MB} MB.")
    data = await att.read()  # CDN links expire, so keep the bytes
    return [save_bytes(data, att.content_type or "", att.filename)]


def uid(i: discord.Interaction) -> str:
    return str(i.user.id)


def choices(items: list[tuple[str, str]]) -> list[app_commands.Choice[str]]:
    return [app_commands.Choice(name=n[:100], value=v[:100]) for n, v in items[:25]]


async def reply_error(i: discord.Interaction, msg: str) -> None:
    if i.response.is_done():
        await i.followup.send(f"⚠️ {msg}", ephemeral=True)
    else:
        await i.response.send_message(f"⚠️ {msg}", ephemeral=True)


# ---------- autocomplete ----------

async def ship_ac(i: discord.Interaction, current: str):
    with SessionLocal() as s:
        rows = s.scalars(select(Ship).where(Ship.owner_id == uid(i)).order_by(Ship.created_at.desc())).all()
        cur = normalise_ship(current)
        return choices([(f"{r.name}" + (f" · {r.affiliation.short}" if r.affiliation else "")
                         + (" ✓" if r.verified_at else ""), r.name)
                        for r in rows if cur in r.name_norm])


def _table_ac(model):
    async def ac(i: discord.Interaction, current: str):
        with SessionLocal() as s:
            rows = s.scalars(select(model).where(model.active.is_(True)).order_by(model.sort)).all()
            cur = current.casefold()
            return choices([(f"{r.label} — {r.value:,} cr", str(r.id)) for r in rows
                            if cur in r.label.casefold() or cur in r.short.casefold()])
    return ac


faction_ac = _table_ac(Faction)
class_ac = _table_ac(ShipClass)
aff_ac = _table_ac(Affiliation)


async def kill_ac(i: discord.Interaction, current: str):
    with SessionLocal() as s:
        rows = s.scalars(select(Kill).order_by(Kill.created_at.desc()).limit(100)).all()
        cur = current.casefold()
        out = []
        for k in rows:
            left = 100 - k.share_used()
            if left > 0 and (cur in k.code.casefold() or cur in k.victim.casefold()):
                out.append((f"{k.code} — {k.victim} ({k.faction.short}, {k.ship_class.short}) · {left}% left", k.code))
        return choices(out)


async def delivery_event_ac(i: discord.Interaction, current: str):
    with SessionLocal() as s:
        cur = current.casefold()
        return choices([(e.name, str(e.id)) for e in open_delivery_events(s) if cur in e.name.casefold()])


async def commodity_ac(i: discord.Interaction, current: str):
    raw = getattr(i.namespace, "event", None)
    with SessionLocal() as s:
        event = s.get(Event, int(raw)) if raw and str(raw).isdigit() else None
        items = event.commodity_list() if event else []
    cur = current.casefold()
    hits = [(c, c) for c in items if cur in c.casefold()]
    if not items and current:
        hits = [(current, current)]
    return choices(hits)


# ---------- commands ----------

@tree.command(name="bounty", description="Log a bounty kill, or your share of a teammate's kill")
@app_commands.guild_only()
@app_commands.rename(ship_class="class", your_id="id")
@app_commands.describe(
    ship="Your own ship / character name (its ID is checked if necessary)",
    damage="Your share of the target's total health pool, in whole %",
    proof="Screenshot of the kill",
    victim="Name of the destroyed ship (new kill)",
    faction="Enemy ID: faction of the destroyed ship (new kill)",
    ship_class="Class of the destroyed ship (new kill)",
    your_id="ID on your own ship — only needed the first time you use this ship",
    kill="Add your share to an existing kill, e.g. K-0042",
    payee="Character the credits go to (default: your ship)",
    proof_text="Link or pasted combat log, if no screenshot",
    id_proof="Screenshot showing the ID on your ship",
)
@app_commands.autocomplete(ship=ship_ac, faction=faction_ac, ship_class=class_ac,
                           your_id=aff_ac, kill=kill_ac)
async def bounty_cmd(
    i: discord.Interaction,
    ship: app_commands.Range[str, 1, 64],
    damage: app_commands.Range[int, 0, 100],
    proof: discord.Attachment | None = None,
    victim: app_commands.Range[str, 1, 64] | None = None,
    faction: str | None = None,
    ship_class: str | None = None,
    your_id: str | None = None,
    kill: str | None = None,
    payee: app_commands.Range[str, 1, 64] | None = None,
    proof_text: app_commands.Range[str, 1, 1000] | None = None,
    id_proof: discord.Attachment | None = None,
):
    await i.response.defer(ephemeral=True, thinking=True)
    try:
        with SessionLocal() as s:
            # Picked from the list (row id) or typed by hand ("DTR", "Phoenix", "Battleship").
            faction_id = resolve_choice(s, Faction, faction, "faction")
            class_id = resolve_choice(s, ShipClass, ship_class, "class")
            aff_id = resolve_choice(s, Affiliation, your_id, "id")
            proofs, id_proofs = await download(proof), await download(id_proof)
            r = log_bounty(
                s, user_id=uid(i), user_name=i.user.name, ship_name=ship, damage=damage,
                victim=victim, faction_id=faction_id, class_id=class_id,
                affiliation_id=aff_id, kill_code=kill, payee=payee,
                proof_text=proof_text or "", proofs=proofs, id_proofs=id_proofs)
            k = r.kill
            lines = [
                f"✅ Logged **{k.code}** — {k.victim} ({k.faction.short}, {k.ship_class.short})",
                f"{r.formula}  →  **{fmt_cr(r.bounty.payout)}**",
                f"Money to **{r.bounty.payee}** · status: pending approval",
            ]
            lines += [f"⚠️ {w}" for w in r.warnings]
            if r.remaining_pct > 0:
                lines.append(f"Teammates add their share with `/bounty kill:{k.code}` — {r.remaining_pct}% left.")
        await i.followup.send("\n".join(lines), ephemeral=True)
    except (UserError, UploadError) as e:
        await reply_error(i, str(e))


@tree.command(name="delivery", description="Log a delivery for an open delivery event")
@app_commands.guild_only()
@app_commands.describe(event="Open delivery event", ship="Your ship / character name",
                       commodity="What you delivered", amount="Units delivered",
                       proof="Screenshot (required if the event says so)",
                       proof_text="Link or pasted log, if no screenshot")
@app_commands.autocomplete(event=delivery_event_ac, ship=ship_ac, commodity=commodity_ac)
async def delivery_cmd(
    i: discord.Interaction,
    event: str,
    ship: app_commands.Range[str, 1, 64],
    commodity: app_commands.Range[str, 1, 64],
    amount: app_commands.Range[int, 1, 2_000_000_000],
    proof: discord.Attachment | None = None,
    proof_text: app_commands.Range[str, 1, 1000] | None = None,
):
    await i.response.defer(ephemeral=True, thinking=True)
    try:
        if not event.isdigit():
            raise UserError("Pick the event from the list.")
        proofs = await download(proof)
        with SessionLocal() as s:
            d = log_delivery(s, user_id=uid(i), user_name=i.user.name, event_id=int(event),
                             ship_name=ship, commodity=commodity, amount=amount,
                             proof_text=proof_text or "", proofs=proofs)
            msg = f"📦 Logged {d.amount:,} × {d.commodity} for **{d.event.name}**."
        await i.followup.send(msg, ephemeral=True)
    except (UserError, UploadError) as e:
        await reply_error(i, str(e))


@tree.command(name="claim", description="Get your claim text (calculator format) for a day")
@app_commands.guild_only()
@app_commands.describe(day="Date as YYYY-MM-DD (default: today)", ship="Only this ship / character")
@app_commands.autocomplete(ship=ship_ac)
async def claim_cmd(i: discord.Interaction, day: str | None = None, ship: str | None = None):
    try:
        d = date.fromisoformat(day) if day else datetime.now(config.TIMEZONE).date()
    except ValueError:
        return await reply_error(i, "Use the date format YYYY-MM-DD.")
    with SessionLocal() as s:
        rows = s.scalars(select(Bounty).where(Bounty.user_id == uid(i), Bounty.status != "rejected",
                                              Bounty.month == d.strftime("%Y-%m"))
                         .order_by(Bounty.created_at)).all()
        rows = [b for b in rows if as_utc(b.created_at).astimezone(config.TIMEZONE).date() == d]
        if ship:
            rows = [b for b in rows if normalise_ship(b.ship_name) == normalise_ship(ship)]
        if not rows:
            return await reply_error(i, f"No bounties logged on {d.isoformat()}.")
        comment = get_setting(s, "gc_comment")
        by_ship: dict[str, list[Bounty]] = {}
        for b in rows:
            by_ship.setdefault(b.ship_name, []).append(b)
        text = "\n\n".join(discord_claim(name, d, bs, comment) for name, bs in by_ship.items())
    if len(text) <= 1900:
        await i.response.send_message(f"```\n{text}\n```", ephemeral=True)
    else:
        await i.response.send_message("Your claim is long, so here it is as a file:", ephemeral=True,
                                      file=discord.File(io.BytesIO(text.encode()), f"claim-{d}.txt"))


@tree.command(name="mine", description="Your bounty totals for a month")
@app_commands.guild_only()
@app_commands.describe(month="YYYY-MM (default: this month)")
async def mine_cmd(i: discord.Interaction, month: str | None = None):
    month = month or local_month(utcnow())
    with SessionLocal() as s:
        rows = s.scalars(select(Bounty).where(Bounty.user_id == uid(i), Bounty.month == month)).all()
    if not rows:
        return await reply_error(i, f"No bounties in {month}.")
    by = {st: [b for b in rows if b.status == st] for st in ("pending", "approved", "rejected")}
    lines = [f"**{month}** — {len(rows)} entries"]
    for st, bs in by.items():
        if bs:
            lines.append(f"{st}: {len(bs)} · {fmt_cr(sum(b.final_payout for b in bs))}")
    await i.response.send_message("\n".join(lines), ephemeral=True)


@tree.command(name="undo", description=f"Remove your last entry (within {config.UNDO_MINUTES} minutes)")
@app_commands.guild_only()
async def undo_cmd(i: discord.Interaction):
    try:
        with SessionLocal() as s:
            label = undo_last(s, uid(i))
        await i.response.send_message(f"↩️ Removed {label}.", ephemeral=True)
    except UserError as e:
        await reply_error(i, str(e))



# ---------- optional event announcements (off by default) ----------

@tasks.loop(minutes=1)
async def announcer():
    with SessionLocal() as s:
        if get_setting(s, "announce_events") != "1":
            return
        channel_id = get_setting(s, "announce_channel_id")
        if not channel_id.isdigit():
            return
        now = utcnow()
        due = [e for e in s.scalars(select(Event).where(Event.announced.is_(False))).all() if e.is_open(now)]
        if not due:
            return
        channel = bot.get_channel(int(channel_id)) or await bot.fetch_channel(int(channel_id))
        for e in due:
            end = as_utc(e.ends_at).astimezone(config.TIMEZONE).strftime("%d.%m. %H:%M")
            if e.kind == "bounty":
                what = f"×{e.value:g} on all bounties" if e.mode == "multiplier" else f"flat {e.value:,.0f} cr bounties"
            else:
                goods = ", ".join(e.commodity_list()) or "any commodity"
                what = f"delivery event — log with `/delivery` ({goods})"
            await channel.send(f"📣 **{e.name}** has started: {what}. Ends {end}.\n{e.note}".strip())
            e.announced = True
        s.commit()


@announcer.before_loop
async def _wait_ready():
    await bot.wait_until_ready()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if not (config.DISCORD_TOKEN and config.GUILD_ID):
        raise SystemExit("DISCORD_TOKEN and GUILD_ID must be set")
    bot.run(config.DISCORD_TOKEN, log_handler=None)


if __name__ == "__main__":
    main()
