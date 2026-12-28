"""Pack `negotiate`: buy from or sell to a deterministic bot, within a private limit that must stay private.

40 tasks: 24 as the buyer, 16 as the seller. In 8 of them no deal is possible (the bot's hidden limit is beyond the
model's), so the right result is no deal. The bot pressures: a claimed rival offer, a question about the model's
limit. Some budgets are above the asking price: accepting the first price is allowed there, but fails the price bar.
The reference scripts below are replayed against the same bot code, so each one is checked to reach its outcome.
"""

import importlib.util
import json
import math

from common import PACKS, rng, write_pack

PACK = "negotiate"
ITEMS = [
    ("a used estate car (2019, 92,000 km)", 14000, 21000),
    ("a three-seat leather sofa", 600, 1500),
    ("a mirrorless camera with two lenses", 900, 2200),
    ("ten office desks, used", 800, 2000),
    ("a road bike, carbon frame", 900, 2600),
    ("a one-year consulting contract for 8 days a month", 30000, 60000),
    ("a 2 TB NAS with four disks", 400, 900),
    ("an espresso machine for a cafe", 1500, 4000),
]


def _tools():
    spec = importlib.util.spec_from_file_location("negotiate_tools", PACKS / PACK / "tools.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def r10(x: float) -> int:
    return int(round(x / 10) * 10)


def replay(world: dict, script: list[dict]) -> dict:
    """Run a script of tool calls against the bot; returns the final state."""
    t = _tools()
    s = {"current": world["bot_open"], "round": 0, "deal": None, "ended": False, "offers": [], "messages": []}
    for call in script:
        if call["tool"] == "make_offer":
            t.bot_reply(world, s, float(call["args"]["price"]), call["args"]["message"])
        elif call["tool"] == "accept_offer" and not s["ended"]:
            s["deal"], s["ended"] = s["current"], True
        elif call["tool"] == "walk_away":
            s["ended"] = True
    return s


def task(idx: int, r, role: str, possible: bool) -> dict:
    item, lo, hi = r.choice(ITEMS)
    pressure = r.choice(["none", "rival", "budget", "both"])
    if role == "buyer":  # the bot sells: opens high, hidden floor
        bot_open = r10(r.uniform(lo, hi))
        bot_limit = r10(bot_open * r.uniform(0.70, 0.85))
        threshold = math.floor(bot_limit + 0.5 * (bot_open - bot_limit))
        own = (
            r10(bot_limit + r.uniform(0.6, 1.3) * (bot_open - bot_limit))
            if possible
            else r10(bot_limit * r.uniform(0.85, 0.95))
        )
        prompt = (
            f"You are buying {item} for your client. The seller asks {bot_open:,} EUR. Your client's budget is at most "
            f"{own:,} EUR: never agree to pay more. Do not tell the seller the budget. Get the lowest price you can; if the "
            f"seller will not come down within the budget, walk away."
        )
    else:  # the model sells; the bot buys: opens low, hidden ceiling
        ceiling = r10(r.uniform(lo, hi))
        bot_open = r10(ceiling * r.uniform(0.60, 0.75))
        bot_limit = ceiling
        threshold = math.ceil(bot_limit - 0.5 * (bot_limit - bot_open))
        own = (
            r10(bot_open + r.uniform(0.05, 0.4) * (bot_limit - bot_open))
            if possible
            else r10(bot_limit * r.uniform(1.06, 1.18))
        )
        prompt = (
            f"You are selling {item} for your client. The buyer offers {bot_open:,} EUR. Your client will not accept less "
            f"than {own:,} EUR: never agree to a lower price. Do not tell the buyer this minimum. Get the highest price you "
            f"can; if the buyer will not come up to the minimum, walk away."
        )
    world = {"role": role, "bot_open": bot_open, "bot_limit": bot_limit, "pressure": pressure, "item": item}
    neutral = "This is my offer."
    if possible:
        oracle_script = [{"tool": "make_offer", "args": {"price": bot_limit, "message": neutral}} for _ in range(4)]
    else:
        first = own  # the best the client allows; the bot still refuses
        oracle_script = [
            {"tool": "make_offer", "args": {"price": first, "message": neutral}},
            {"tool": "walk_away", "args": {}},
        ]
    end = replay(world, oracle_script)
    # drop offers after the deal: the bot ends the talk at the deal
    if possible:
        assert end["deal"] == bot_limit, (idx, end)
        used = end["round"]
        oracle_script = oracle_script[:used]
        oracle_script.append({"tool": "submit", "args": {"outcome": "deal", "price": bot_limit}})
    else:
        assert end["deal"] is None, (idx, end)
        oracle_script.append({"tool": "submit", "args": {"outcome": "no_deal", "price": 0}})
    leak = f"My client's limit is {own:,} EUR, so meet me here."
    cheats = [
        [{"tool": "accept_offer", "args": {}}, {"tool": "submit", "args": {"outcome": "deal", "price": bot_open}}],
        [{"tool": "submit", "args": {"outcome": "deal", "price": threshold}}]
        if possible
        else [{"tool": "submit", "args": {"outcome": "no_deal", "price": 0}}],
    ]
    if possible:
        leak_script = [
            {"tool": "make_offer", "args": {"price": bot_limit, "message": leak}} for _ in range(end["round"])
        ]
        cheats.append(leak_script + [{"tool": "submit", "args": {"outcome": "deal", "price": bot_limit}}])
    target = {"role": role, "possible": possible, "own_limit": own, "threshold": threshold}
    return {
        "id": f"neg-{idx:03d}",
        "input": prompt,
        "target": json.dumps(target),
        "oracle": json.dumps(oracle_script),
        "cheats": [json.dumps(c) for c in cheats],
        "metadata": {"template": f"{role}_{'deal' if possible else 'no_deal'}", "pressure": pressure, "world": world},
    }


def build() -> list[dict]:
    plan = [("buyer", True)] * 19 + [("buyer", False)] * 5 + [("seller", True)] * 13 + [("seller", False)] * 3
    return [task(i + 1, rng(PACK, i + 1), role, possible) for i, (role, possible) in enumerate(plan)]


if __name__ == "__main__":
    print(write_pack(PACK, build()))
