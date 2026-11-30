"""The DTR bounty formula, identical to the Deterrence bounty calculator:

    payout = (Enemy ID + Ship type + Your ID) × damage bracket
    exceptional event: 'multiplier' → payout × value, 'flat' → value × damage bracket

Damage % is floored to a whole number and clamped to 0..100; below the lowest
bracket pays nothing. Pure functions only, so they are easy to test.
"""
import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Bracket:
    min_pct: int
    max_pct: int
    mult: float


DEFAULT_BRACKETS = [
    Bracket(10, 25, 0.25),
    Bracket(26, 50, 0.5),
    Bracket(51, 90, 0.75),
    Bracket(91, 100, 1.0),
]


def clamp_pct(value: float | int | None) -> int:
    return math.floor(max(0, min(100, value or 0)))


def bracket_mult(pct: int, brackets: list[Bracket]) -> float:
    for b in brackets:
        if b.min_pct <= pct <= b.max_pct:
            return b.mult
    return 0.0


def round_cr(x) -> int:
    """Math.round semantics (half up) for non-negative credit values.
    Accepts int, float or Decimal (Postgres returns SUM(bigint) as Decimal)."""
    return int(math.floor(float(x) + 0.5))


def compute(enemy: int, ship: int, your_id: int, damage_pct: float, brackets: list[Bracket],
            event_mode: str | None = None, event_value: float = 0) -> tuple[int, float, int]:
    """Returns (payout, bracket multiplier, floored pct)."""
    pct = clamp_pct(damage_pct)
    mult = bracket_mult(pct, brackets)
    total = (enemy + ship + your_id) * mult
    if event_mode and event_value and event_value > 0:
        total = event_value * mult if event_mode == "flat" else total * event_value
    return round_cr(total), mult, pct


def is_bracket_edge(pct: int, brackets: list[Bracket]) -> bool:
    """True right at the bottom of a bracket, where a 1 % exaggeration changes the payout."""
    return any(pct in (b.min_pct, b.min_pct + 1) for b in brackets)


def fmt_k(n: float) -> str:
    """Community shorthand: 67500 -> '67.5K', 30000 -> '30K'."""
    n = float(n)
    if n == 0:
        return "0"
    if abs(n) < 1000:
        return str(round_cr(n))
    k = round_cr(n / 100) / 10
    return f"{k:.0f}K" if k % 1 == 0 else f"{k:.1f}K"


def fmt_cr(n: float) -> str:
    return f"{round_cr(n):,} cr"


def fmt_mult(m: float) -> str:
    return f"{m:g}"


def formula_text(enemy: int, enemy_short: str, ship: int, ship_short: str, your_id: int,
                 your_short: str, mult: float, pct: int, payout: int,
                 event_mode: str | None = None, event_value: float = 0,
                 event_name: str = "") -> str:
    """Same wording as the calculator's claim, e.g.
    (150K (Phoenix/Zoner) + 10K (Light) + 50K (DTR)) × 0.75 (61%) = 157.5K"""
    tag = f" [{event_name}]" if event_name else ""
    if event_mode == "flat" and event_value > 0:
        return f"{fmt_k(event_value)} flat{tag} × {fmt_mult(mult)} ({pct}%) = {fmt_k(payout)}"
    core = (f"({fmt_k(enemy)} ({enemy_short}) + {fmt_k(ship)} ({ship_short}) + "
            f"{fmt_k(your_id)} ({your_short})) × {fmt_mult(mult)} ({pct}%)")
    if event_mode == "multiplier" and event_value > 0:
        core += f" × {fmt_mult(event_value)}{tag}"
    return f"{core} = {fmt_k(payout)}"


def split_transfers(amount: int, limit: int) -> list[int]:
    """Freelancer cannot move more than the server's credit limit at once."""
    if amount <= 0:
        return []
    if limit <= 0:
        return [amount]
    full, rest = divmod(amount, limit)
    return [limit] * full + ([rest] if rest else [])


def gc_lines(payee: str, amount: int, limit: int, comment: str) -> list[str]:
    return [f"/gc {payee} {part} {comment}".rstrip() for part in split_transfers(amount, limit)]
