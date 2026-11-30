"""Builds the claim text in the exact format of the Deterrence calculator's Discord template."""
from datetime import date

from . import config
from .models import Bounty
from .payout import formula_text


def bounty_formula(b: Bounty) -> str:
    k = b.kill
    return formula_text(b.enemy_value, k.faction.short, b.class_value, k.ship_class.short,
                        b.aff_value, b.affiliation.short, b.mult, b.damage_pct, b.payout,
                        b.event_mode, b.event_value, b.event.name if b.event else "")


def discord_claim(character: str, day: date, bounties: list[Bounty], gc_comment: str) -> str:
    total = sum(b.final_payout for b in bounties)
    payees = sorted({b.payee for b in bounties})
    victims = "\n".join(f"{b.kill.victim}, {b.kill.faction.short} {b.kill.ship_class.short}"
                        for b in bounties)
    amounts = "\n".join(bounty_formula(b) for b in bounties)
    proofs = "\n".join(
        (b.proof_text or "") + ("\n" if b.proof_text else "") + f"{config.PUBLIC_URL}/bounties?kill={b.kill.code}"
        for b in bounties)
    ids = "\n".join(f"{config.PUBLIC_URL}/ships" for b in bounties[:1])
    return (
        f"- Character's Name:\n{character}\n\n"
        f"- Date: {day.isoformat()}\n\n"
        f"- Kills / piracy victims:\n{victims}\n\n"
        f"- Amount owed and where is the money going to:\n{amounts}\n"
        f"Money to {', '.join(payees)}\n\n"
        f"- Proof of the kill (links or direct image)\n{proofs}\n\n"
        f"- Visual evidence of affiliation (ID on ship used for the task):\n{ids}\n\n"
        f"/gc {character} {total} {gc_comment}"
    )
