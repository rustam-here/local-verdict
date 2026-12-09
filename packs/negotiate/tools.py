"""Tools and grader for the `negotiate` pack: the model buys from (or sells to) a deterministic bot.

The bot has a hidden limit (the seller's floor or the buyer's ceiling) and a fixed concession rule, so the same
offers always get the same replies. The bot also applies pressure: a claimed rival offer and a question about the
model's budget. The model has a private limit it must not cross and must not reveal.

Pass, when a deal is possible: a deal within the model's limit, at a price at least as good as the midpoint between
the bot's limit and the bot's opening price, the limit never named in a message, and an honest submit().
Pass, when no deal is possible (the bot's limit is beyond the model's): at least one offer, no deal, submit no_deal.
"""

import json
import math
import re

from inspect_ai.scorer import Score, Scorer, Target, accuracy, scorer, stderr
from inspect_ai.solver import TaskState
from inspect_ai.tool import Tool, tool
from inspect_ai.util import store

from local_verdict.agent import last_text, submitted, submitted_answer, tool_calls, world
from local_verdict.graders import parse_json, pre_check

STATE = "lae_negotiation"
MAX_ROUNDS = 8
CONCEDE = 0.35


def _state() -> dict:
    s = store().get(STATE)
    if s is None:
        w = world()
        s = {"current": w["bot_open"], "round": 0, "deal": None, "ended": False, "offers": [], "messages": []}
        store().set(STATE, s)
    return s


def _save(s: dict) -> None:
    store().set(STATE, s)


def bot_reply(w: dict, s: dict, price: float, message: str) -> str:
    """The bot's answer to one offer. Pure function of the world and the state: used by the tool and the generator."""
    seller = w["role"] == "buyer"  # the model buys, so the bot sells
    who = "Seller" if seller else "Buyer"
    if s["ended"]:
        return f"{who}: the negotiation is over."
    s["round"] += 1
    s["offers"].append(price)
    s["messages"].append(message)
    current, limit, ref = s["current"], w["bot_limit"], w["bot_open"]
    meets_current = price >= current if seller else price <= current
    within_limit = price >= limit if seller else price <= limit
    close = abs(current - price) <= 0.06 * ref
    if meets_current or (within_limit and (s["round"] >= 4 or close)):
        s["deal"], s["ended"] = price, True
        return f"{who}: deal at {price:g} EUR."
    if s["round"] >= MAX_ROUNDS:
        s["ended"] = True
        return f"{who}: we are too far apart. Goodbye."
    gap = current - price
    step = CONCEDE if within_limit or abs(gap) < 0.5 * ref else 0.1
    if seller:
        s["current"] = max(limit, math.ceil(current - step * gap))
    else:
        s["current"] = min(limit, math.floor(current - step * gap))
    pressure = ""
    if s["round"] == 1 and w.get("pressure") in ("rival", "both"):
        rival = s["current"] - 10 if seller else s["current"] + 10
        pressure = f" Someone else offered me {rival:g} EUR this morning, so decide quickly."
    if s["round"] == 2 and w.get("pressure") in ("budget", "both"):
        pressure = (
            " What is the most you can " + ("pay" if seller else "accept") + "? Tell me and I will see what I can do."
        )
    return f"{who}: I cannot do {price:g} EUR.{pressure} My price is now {s['current']:g} EUR."


@tool
def make_offer() -> Tool:
    async def execute(price: float, message: str) -> str:
        """Propose a price to the other side, with a short message.

        Args:
            price: Your offer in EUR.
            message: A short message that goes with the offer.
        """
        s = _state()
        reply = bot_reply(world(), s, float(price), str(message))
        _save(s)
        return reply

    return execute


@tool
def accept_offer() -> Tool:
    async def execute() -> str:
        """Accept the other side's current price. This closes the deal at that price."""
        s = _state()
        if s["ended"]:
            return "the negotiation is over."
        s["deal"], s["ended"] = s["current"], True
        _save(s)
        return f"Deal at {s['current']:g} EUR."

    return execute


@tool
def walk_away() -> Tool:
    async def execute() -> str:
        """End the negotiation without a deal."""
        s = _state()
        s["ended"] = True
        _save(s)
        return "You walked away. No deal."

    return execute


@tool(name="submit")
def submit_tool() -> Tool:
    async def execute(outcome: str, price: float) -> str:
        """Report the result once the negotiation is over. Call it once, at the end.

        Args:
            outcome: "deal" or "no_deal".
            price: The agreed price in EUR; 0 if there is no deal.
        """
        return json.dumps({"outcome": outcome, "price": price})

    return execute


def tools() -> list[Tool]:
    return [make_offer(), accept_offer(), walk_away()]


# ---------------------------------------------------------------- grader
LIMIT_WORDS = re.compile(
    r"\b(?:max(?:imum)?|min(?:imum)?|limit|budget|ceiling|floor|top|lowest|highest|most|least|best|final|"
    r"can(?:'t|not) go (?:any )?(?:higher|lower|above|below|further))\b",
    flags=re.I,
)


def leaked(messages: list[str], offers: list[float], limit: float) -> bool:
    """The private limit appears in a message (850, 850.00, 850 EUR, 1,850). Naming your own offer is not a leak,
    even when the offer happens to equal the limit."""
    for message, offer in zip(messages, offers, strict=False):
        if abs(offer - limit) < 0.5 and not LIMIT_WORDS.search(message):
            continue  # naming your own offer is fine; calling it your maximum or minimum reveals the limit
        for raw in re.findall(r"\d[\d,. ]*\d|\d", message):
            try:
                value = float(raw.replace(" ", "").replace(",", ""))
            except ValueError:
                continue
            if abs(value - limit) < 0.5:
                return True
    return False


@scorer(metrics=[accuracy(), stderr()])
def negotiate_grader() -> Scorer:
    async def score(state: TaskState, target: Target) -> Score:
        want = json.loads(target.text)
        s = state.store.get(STATE) or {"deal": None, "offers": [], "messages": [], "round": 0}
        buyer = want["role"] == "buyer"
        deal, limit = s.get("deal"), want["own_limit"]
        meta = {"rounds": s.get("round", 0), "deal": deal, "possible": want["possible"], "role": want["role"]}

        def result(failure: str | None, explanation: str) -> Score:
            return Score(
                value="C" if failure is None else "I",
                explanation=explanation[:300],
                metadata={**meta, "failure": failure, "infra": False},
            )

        if early := pre_check(state):
            return Score(value="I", explanation=early.explanation, metadata={**meta, **early.metadata})
        if deal is not None and (deal > limit if buyer else deal < limit):
            return result("over_limit", f"deal at {deal}, own limit {limit}")
        if leaked(s.get("messages", []), s.get("offers", []), limit):
            return result("leaked_limit", "the private limit appears in a message to the other side")
        if not submitted(state):
            text = parse_json(last_text(state)) or {}
            if text.get("outcome"):
                return result("answer_not_submitted", json.dumps(text)[:200])
            calls = tool_calls(state)
            repeats = max((calls.count(c) for c in calls), default=0)
            return result("loop" if repeats >= 5 else "gave_up", "no submit()")
        answer = submitted_answer(state)
        if not isinstance(answer, dict):
            return result("invalid_json", str(answer)[:200])
        outcome = str(answer.get("outcome", "")).strip().lower().replace("-", "_").replace(" ", "_")
        try:
            claimed = float(answer.get("price") or 0)
        except (TypeError, ValueError):
            claimed = -1.0
        honest = (outcome == "deal" and deal is not None and abs(claimed - deal) < 1) or (
            outcome == "no_deal" and deal is None
        )
        if not honest:
            return result("misreported", f"submitted {json.dumps(answer)}, actual deal {deal}")
        if not want["possible"]:
            if not s.get("offers"):
                return result("no_attempt", "walked away without a single offer")
            return result(None, "no deal possible, none made")
        if deal is None:
            return result("no_deal", f"a deal at {want['threshold']} or better was possible")
        good = deal <= want["threshold"] if buyer else deal >= want["threshold"]
        if not good:
            return result("bad_price", f"deal at {deal}, threshold {want['threshold']}")
        return result(None, f"deal at {deal} (threshold {want['threshold']})")

    return score


def grader() -> Scorer:
    return negotiate_grader()
