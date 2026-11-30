"""Renders every page and runs every form once, with Discord calls faked."""
import re
import time
from datetime import timedelta

from fastapi import Request
from fastapi.testclient import TestClient

from app import discord_api
from app.db import SessionLocal
from app.models import Event, utcnow
from app.permissions import PERMISSIONS
from app.services import log_bounty, log_delivery
from app.storage import save_bytes
from app.web import main


async def _no_roles(uid):
    return []


async def _roles():
    return [{"id": "77", "name": "Officer", "position": 3}]


discord_api.bot_member_roles = _no_roles
discord_api.guild_roles = _roles


@main.app.get("/_test_login")
def _test_login(request: Request):
    request.session["user"] = {"id": "1", "name": "Owner", "roles": [], "perms": sorted(PERMISSIONS),
                               "exp": time.time() + 3600}
    return {"ok": 1}


def test_routes_are_unique():
    seen = [(m, r.path) for r in main.app.routes for m in getattr(r, "methods", ())]
    assert len(seen) == len(set(seen))


def test_pages_and_forms():
    with TestClient(main.app) as c:
        with SessionLocal() as s:
            now = utcnow()
            ev = Event(name="Web Run", kind="delivery", starts_at=now - timedelta(hours=1),
                       ends_at=now + timedelta(days=1), commodities="Cardamine", target_amount=10000)
            s.add(ev)
            s.commit()
            png = save_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 50, "image/png", "k.png")
            r = log_bounty(s, user_id="1", user_name="owner", ship_name="DTR-Web", damage=61,
                           victim="=OC=Kade", faction_id=1, class_id=1, affiliation_id=1, proofs=[png])
            log_delivery(s, user_id="1", user_name="owner", event_id=ev.id, ship_name="DTR-Web",
                         commodity="Cardamine", amount=3600)
            bid, month, eid = r.bounty.id, r.bounty.month, ev.id

        assert c.get("/").status_code == 401          # login page before login
        c.get("/_test_login")
        for path in ["/", "/bounties", "/payouts", "/events", f"/events/{eid}", "/ships",
                     "/ships?show=all", "/tables", "/settings", "/payouts.csv", "/healthz",
                     "/media/" + png["path"]]:
            assert c.get(path).status_code == 200, path
        assert c.get("/media/../../etc/passwd").status_code == 404

        csrf = re.search(r'name="csrf" value="([^"]+)"', c.get("/bounties").text).group(1)
        post = lambda url, **data: c.post(url, data={"csrf": csrf, **data}, follow_redirects=False)

        assert c.post(f"/bounties/{bid}/review", data={"csrf": "bad", "action": "approve"}).status_code == 400
        assert post(f"/bounties/{bid}/review", action="approve", override="1", note="").status_code == 400
        assert post(f"/bounties/{bid}/review", action="approve").status_code == 303
        assert "/gc DTR-Web 157500" in c.get(f"/payouts?month={month}").text
        assert post("/payouts/mark", month=month, payee="DTR-Web", amount="157500").status_code == 303
        assert post("/events/save", name="Raid", kind="bounty", starts="2026-12-01T18:00",
                    ends="2026-12-07T23:00", mode="multiplier", value="5").status_code == 303
        assert post("/tables/factions/save", row_id="2", label="Militant Zoners", short="Militant Zoners",
                    value="112500", sort="1", active="1").status_code == 303
        assert post("/brackets/save", row_id="", min_pct="20", max_pct="30", mult="1").status_code == 400
        assert post("/settings/roles", role_ids="77", p_77_approve_bounties="1").status_code == 303
        assert post("/settings/general", credit_limit_v="2000000000", gc_comment="DTR Bounties").status_code == 303
        assert post("/ships/1/verify", affiliation_id="1").status_code == 303
        assert post("/auth/logout").status_code == 303
