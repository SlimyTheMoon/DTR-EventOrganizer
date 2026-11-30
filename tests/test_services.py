from datetime import timedelta

import pytest
from sqlalchemy import select

from app.db import SessionLocal, init_db
from app.models import Affiliation, Event, Faction, Ship, ShipClass, utcnow
from app.services import UserError, log_bounty, log_delivery, undo_last

init_db()


def ids(s):
    f = s.scalar(select(Faction).where(Faction.short == "Phoenix/Zoner"))
    c = s.scalar(select(ShipClass).where(ShipClass.short == "Light"))
    dtr = s.scalar(select(Affiliation).where(Affiliation.short == "DTR"))
    none = s.scalar(select(Affiliation).where(Affiliation.short == "None"))
    return f.id, c.id, dtr.id, none.id


def test_bounty_flow_shares_and_cap():
    with SessionLocal() as s:
        f, c, dtr, _ = ids(s)
        r = log_bounty(s, user_id="10", user_name="ash", ship_name="DTR-Ashford", damage=61,
                       victim="=OC=Kade", faction_id=f, class_id=c, affiliation_id=dtr,
                       proof_text="log")
        assert r.bounty.payout == 157500 and r.remaining_pct == 39
        assert "ship_unverified" in r.bounty.flag_list()
        code = r.kill.code

        # teammate joins; ID remembered on second use of the same ship is not needed here
        r2 = log_bounty(s, user_id="11", user_name="bee", ship_name="DTR-Bee", damage=39,
                        affiliation_id=dtr, kill_code=code, proof_text="log")
        assert r2.bounty.mult == 0.5 and r2.remaining_pct == 0
        assert "over_x1" in r2.bounty.flag_list()   # 0.75 + 0.5

        with pytest.raises(UserError, match="0% left"):
            log_bounty(s, user_id="12", user_name="cee", ship_name="DTR-Cee", damage=5,
                       affiliation_id=dtr, kill_code=code, proof_text="log")


def test_ship_remembers_id_and_flags_change_after_verification():
    with SessionLocal() as s:
        f, c, dtr, none = ids(s)
        log_bounty(s, user_id="20", user_name="d", ship_name="Solo One", damage=100, victim="x",
                   faction_id=f, class_id=c, affiliation_id=dtr, proof_text="p")
        r = log_bounty(s, user_id="20", user_name="d", ship_name="solo  one", damage=100, victim="y",
                       faction_id=f, class_id=c, proof_text="p")       # id taken from the ship
        assert r.bounty.aff_value == 50000
        ship = s.scalar(select(Ship).where(Ship.owner_id == "20"))
        ship.verified_at = utcnow()
        s.commit()
        r = log_bounty(s, user_id="20", user_name="d", ship_name="Solo One", damage=100, victim="z",
                       faction_id=f, class_id=c, affiliation_id=none, proof_text="p")
        assert "id_changed" in r.bounty.flag_list()


def test_proof_and_first_id_required():
    with SessionLocal() as s:
        f, c, dtr, _ = ids(s)
        with pytest.raises(UserError, match="proof"):
            log_bounty(s, user_id="30", user_name="e", ship_name="E", damage=50, victim="v",
                       faction_id=f, class_id=c, affiliation_id=dtr)
        with pytest.raises(UserError, match="First log"):
            log_bounty(s, user_id="30", user_name="e", ship_name="E2", damage=50, victim="v",
                       faction_id=f, class_id=c, proof_text="p")


def test_bounty_event_applies_automatically():
    with SessionLocal() as s:
        f, c, dtr, _ = ids(s)
        now = utcnow()
        e = Event(name="Raid Week", kind="bounty", starts_at=now - timedelta(hours=1),
                  ends_at=now + timedelta(hours=1), mode="multiplier", value=5)
        s.add(e)
        s.commit()
        r = log_bounty(s, user_id="40", user_name="f", ship_name="F", damage=61, victim="v",
                       faction_id=f, class_id=c, affiliation_id=dtr, proof_text="p")
        assert r.bounty.payout == 787500 and "Raid Week" in r.formula
        s.delete(e)
        r.bounty.event_id = None
        s.commit()


def test_delivery_only_in_open_event_and_undo():
    with SessionLocal() as s:
        now = utcnow()
        e = Event(name="Cardamine Run", kind="delivery", starts_at=now - timedelta(hours=1),
                  ends_at=now + timedelta(days=1), commodities="Cardamine\nBoron")
        closed = Event(name="Old", kind="delivery", starts_at=now - timedelta(days=3),
                       ends_at=now - timedelta(days=2))
        s.add_all([e, closed])
        s.commit()
        d = log_delivery(s, user_id="50", user_name="g", event_id=e.id, ship_name="G",
                         commodity="cardamine", amount=3600)
        assert d.commodity == "Cardamine"
        with pytest.raises(UserError, match="only counts"):
            log_delivery(s, user_id="50", user_name="g", event_id=e.id, ship_name="G",
                         commodity="Gold", amount=1)
        with pytest.raises(UserError, match="not open"):
            log_delivery(s, user_id="50", user_name="g", event_id=closed.id, ship_name="G",
                         commodity="x", amount=1)
        assert "3,600" in undo_last(s, "50")


def test_typed_choices_are_resolved():
    from app.services import resolve_choice
    with SessionLocal() as s:
        f, _, dtr, _ = ids(s)
        cap = s.scalar(select(ShipClass).where(ShipClass.short == "Capital")).id
        assert resolve_choice(s, Affiliation, "DTR", "id") == dtr
        assert resolve_choice(s, Affiliation, "dtr", "id") == dtr
        assert resolve_choice(s, Affiliation, str(dtr), "id") == dtr      # picked from the list
        assert resolve_choice(s, Faction, "Phoenix", "faction") == f
        assert resolve_choice(s, ShipClass, "Battleship", "class") == cap
        assert resolve_choice(s, Faction, None, "faction") is None
        with pytest.raises(UserError, match="Unknown"):
            resolve_choice(s, Faction, "Xyz", "faction")
        with pytest.raises(UserError, match="several"):
            resolve_choice(s, Faction, "police", "faction")
