"""Checks against the Deterrence bounty calculator's numbers."""
from app.payout import (DEFAULT_BRACKETS as B, compute, fmt_k, formula_text, gc_lines,
                        is_bracket_edge, split_transfers)


def test_page_example_phoenix_light_dtr_61pct():
    payout, mult, pct = compute(150000, 10000, 50000, 61, B)
    assert (payout, mult, pct) == (157500, 0.75, 61)


def test_brackets_edges():
    base = (60000, 25000, 50000)
    assert compute(*base, 9, B)[0] == 0          # below 10 % pays nothing
    assert compute(*base, 10, B)[1] == 0.25
    assert compute(*base, 25, B)[1] == 0.25
    assert compute(*base, 26, B)[1] == 0.5
    assert compute(*base, 50, B)[1] == 0.5
    assert compute(*base, 51, B)[1] == 0.75
    assert compute(*base, 90, B)[1] == 0.75
    assert compute(*base, 91, B)[1] == 1.0
    assert compute(*base, 100, B)[0] == 135000


def test_pct_is_floored_and_clamped():
    assert compute(30000, 10000, 0, 50.9, B)[2] == 50
    assert compute(30000, 10000, 0, 150, B)[2] == 100
    assert compute(30000, 10000, 0, -3, B)[0] == 0


def test_shared_kill_can_exceed_x1_like_the_page():
    a = compute(150000, 40000, 50000, 51, B)[0]
    b = compute(150000, 40000, 50000, 49, B)[0]
    assert a + b == 240000 * 1.25


def test_event_multiplier_and_flat():
    assert compute(150000, 10000, 50000, 61, B, "multiplier", 5)[0] == 787500
    assert compute(150000, 10000, 50000, 61, B, "flat", 500000)[0] == 375000
    assert compute(150000, 10000, 50000, 61, B, "flat", 0)[0] == 157500  # blank value falls back


def test_formula_text_matches_calculator_wording():
    assert formula_text(150000, "Phoenix/Zoner", 10000, "Light", 50000, "DTR", 0.75, 61, 157500) == \
        "(150K (Phoenix/Zoner) + 10K (Light) + 50K (DTR)) × 0.75 (61%) = 157.5K"
    assert fmt_k(112500) == "112.5K" and fmt_k(30000) == "30K" and fmt_k(0) == "0"


def test_bracket_edge_flag():
    assert is_bracket_edge(51, B) and is_bracket_edge(10, B) and not is_bracket_edge(70, B)


def test_split_transfers_at_credit_limit():
    assert split_transfers(4_500_000_000, 2_000_000_000) == [2_000_000_000, 2_000_000_000, 500_000_000]
    assert gc_lines("Kade", 157500, 2_000_000_000, "DTR Bounties") == ["/gc Kade 157500 DTR Bounties"]
    assert split_transfers(0, 2_000_000_000) == []


def test_formatting_accepts_postgres_decimal_sums():
    from decimal import Decimal
    from app.payout import fmt_cr
    assert fmt_cr(Decimal(120000)) == "120,000 cr"
    assert fmt_k(Decimal(157500)) == "157.5K"
