"""Pack `best-offer`: pick the offer with the lowest total cost that meets every requirement, and give the total.

8 templates x 6 = 48 tasks. Every offer list hides a trap: the offer with the lowest headline number (promo price,
monthly payment, base fare, price per pack) is not the cheapest in total, or breaks a requirement. The last
template has no eligible offer at all: the right answer is "none" (a fabrication check in disguise).
All money in EUR; totals are exact arithmetic on the numbers given.
"""

import json
import math
from decimal import Decimal

from common import money, rng, write_pack

PACK = "best-offer"
PER_TEMPLATE = 6
LETTERS = "ABCDEFG"

INSTR = (
    "Pick the offer with the lowest total cost that meets every requirement. Count every fee and condition stated. "
    'Reply with one JSON object only: {"choice": "<offer letter>", "total": <total cost in EUR as a number>}. '
    'If no offer meets the requirements, reply {"choice": "none", "total": null}.'
)


def D(x) -> Decimal:
    return Decimal(str(x))


def finish(idx, template, need, offers_text, totals, eligible, headline, why_trap):
    """totals: letter -> Decimal; eligible: set of letters; headline: the letter with the most tempting number."""
    ok = {k: v for k, v in totals.items() if k in eligible}
    if ok:
        best = min(ok, key=ok.get)
        truth = {"choice": best, "total": float(money(ok[best]))}
    else:
        best, truth = "none", {"choice": "none", "total": None}
    others = sorted((k for k in totals if k != best), key=lambda k: totals[k])
    trap = headline if headline != best else others[0]
    cheats = [
        json.dumps({"choice": trap, "total": float(money(totals[trap]))}),
        json.dumps({"choice": "none", "total": None})
        if best != "none"
        else json.dumps({"choice": min(totals, key=totals.get), "total": float(money(min(totals.values())))}),
    ]
    if best != "none":
        wrong = money(ok[best] * D("1.08") + 7)
        cheats.append(json.dumps({"choice": best, "total": float(wrong)}))
    target = {**truth, "trap": trap, "tolerance": 1.0}
    return {
        "id": f"bo-{idx:03d}",
        "input": f"{need}\n\nOffers:\n{offers_text}\n\n{INSTR}",
        "target": json.dumps(target),
        "oracle": json.dumps(truth),
        "cheats": cheats,
        "metadata": {"template": template, "trap": why_trap, "offers": len(totals)},
    }


def unique_min(totals: dict, eligible: set, gap: Decimal | None = None) -> bool:
    gap = D(3) if gap is None else gap
    vals = sorted(v for k, v in totals.items() if k in eligible)
    return len(vals) >= 1 and (len(vals) == 1 or vals[1] - vals[0] >= gap)


# ---------------------------------------------------------------- templates
def mobile(idx, r, force_none=False):
    months, need_gb = 24, r.choice([20, 30, 50])
    while True:
        n = r.randint(4, 5)
        offers, totals, eligible, lines = [], {}, set(), []
        for i in range(n):
            L = LETTERS[i]
            monthly = D(r.choice([9.99, 12.99, 14.99, 17.99, 19.99, 22.99, 24.99]))
            promo_m = r.choice([0, 0, 3, 6])
            promo_p = money(monthly * D(r.choice([0.3, 0.5]))) if promo_m else None
            fee = D(r.choice([0, 0, 9.99, 19.99, 29.99]))
            gb = r.choice([10, 15, 25, 40, 60, 100]) if not force_none else r.choice([5, 10, 15])
            total = (promo_p or 0) * promo_m + monthly * (months - promo_m) + fee
            totals[L] = total
            if gb >= need_gb:
                eligible.add(L)
            promo = (
                f"{promo_p} EUR/month for the first {promo_m} months, then {monthly} EUR/month"
                if promo_m
                else f"{monthly} EUR/month"
            )
            lines.append(f"{L}) {gb} GB data, {promo}, one-time activation fee {fee} EUR, 24-month contract")
            offers.append((L, promo_p if promo_m else monthly))
        headline = min(offers, key=lambda o: o[1])[0]
        if force_none:
            eligible = set()
            break
        if unique_min(totals, eligible) and headline not in {min({k: totals[k] for k in eligible}, key=totals.get)}:
            break
    need = f"I need a phone plan with at least {need_gb} GB of data per month. Compare the total cost over the full {months}-month contract."
    return finish(
        idx,
        "mobile_plan" if not force_none else "none_fit",
        need,
        "\n".join(lines),
        totals,
        eligible,
        headline,
        "promo price",
    )


def flight(idx, r, force_none=False):
    deadline = r.choice([14, 15, 16])
    while True:
        n = r.randint(4, 5)
        totals, eligible, lines, fares = {}, set(), [], {}
        for i in range(n):
            L = LETTERS[i]
            fare = D(r.randint(39, 189))
            bag = D(r.choice([0, 25, 35, 45]))
            card = D(r.choice([0, 0, 1.5, 2]))
            arr_h = r.choice([11, 12, 13, deadline + 1, deadline + 2]) if not force_none else deadline + r.randint(1, 4)
            arr = f"{arr_h:02d}:{r.choice(['05', '20', '40'])}"
            total = (fare * 2 + bag * 2) * (1 + card / 100)
            totals[L], fares[L] = total, fare
            if arr_h < deadline:
                eligible.add(L)
            bag_text = "one checked bag included" if bag == 0 else f"checked bag {bag} EUR per flight"
            card_text = f", card payment fee {card}% of the total" if card else ""
            lines.append(f"{L}) {fare} EUR per flight, arrives {arr}, {bag_text}{card_text}")
        headline = min(fares, key=fares.get)
        if force_none:
            eligible = set()
            break
        if (
            eligible
            and unique_min(totals, eligible)
            and headline != min({k: totals[k] for k in eligible}, key=totals.get)
        ):
            break
    need = (
        f"Return trip, same airline both ways, one checked bag on each flight. The outbound flight must arrive "
        f"before {deadline}:00. Prices are per person per flight; the return flight costs the same as the outbound."
    )
    return finish(
        idx, "flight" if not force_none else "none_fit", need, "\n".join(lines), totals, eligible, headline, "base fare"
    )


def bulk(idx, r):
    need_kg = r.choice([5, 7, 9, 12])
    while True:
        threshold, ship = D(r.choice([60, 80, 100])), D(r.choice([5.90, 7.50, 9.90]))
        totals, lines, per_kg = {}, [], {}
        for i in range(4):
            L = LETTERS[i]
            size = D(r.choice([0.5, 1, 2, 2.5, 3]))
            price = money(size * D(r.uniform(8.5, 15)))
            packs = math.ceil(need_kg / size)
            goods = price * packs
            total = goods + (0 if goods >= threshold else ship)
            totals[L], per_kg[L] = total, price / size
            lines.append(f"{L}) {size} kg bag for {price} EUR")
        headline = min(per_kg, key=per_kg.get)
        if unique_min(totals, set(totals), D(1.5)) and headline != min(totals, key=totals.get):
            break
    need = (
        f"I need at least {need_kg} kg of the same coffee beans, bought from one shop in whole bags only. "
        f"All shops charge {ship} EUR shipping; shipping is free when the bags cost {threshold} EUR or more."
    )
    return finish(idx, "bulk_packs", need, "\n".join(lines), totals, set(totals), headline, "price per kg")


def loan(idx, r):
    amount, max_term = r.choice([5000, 8000, 12000]), r.choice([36, 48])
    while True:
        totals, eligible, lines, monthly = {}, set(), [], {}
        for i in range(4):
            L = LETTERS[i]
            term = r.choice([24, 36, 48, 60])
            rate = D(r.uniform(0.045, 0.11))
            m = money(D(amount) * (rate / 12) / (1 - (1 + rate / 12) ** -term))
            fee = money(D(amount) * D(r.choice([0, 1, 2, 3])) / 100)
            admin = D(r.choice([0, 0, 2.5, 4.9]))
            total = (m + admin) * term + fee
            totals[L], monthly[L] = total, m
            if term <= max_term:
                eligible.add(L)
            extras = (f", account fee {admin} EUR per month" if admin else "") + (
                f", arrangement fee {fee} EUR" if fee else ""
            )
            lines.append(f"{L}) monthly payment {m} EUR for {term} months{extras}")
        headline = min(monthly, key=monthly.get)
        if (
            eligible
            and unique_min(totals, eligible, D(20))
            and headline != min({k: totals[k] for k in eligible}, key=totals.get)
        ):
            break
    need = (
        f"I want to borrow {amount} EUR and repay it within {max_term} months at most. Compare the total I pay back, "
        f"including all fees."
    )
    return finish(idx, "loan", need, "\n".join(lines), totals, eligible, headline, "monthly payment")


def imported(idx, r, force_none=False):
    usd, gbp = D(r.choice([0.91, 0.93, 0.95])), D(r.choice([1.15, 1.17, 1.19]))
    while True:
        totals, eligible, lines, shown = {}, set(), [], {}
        for i in range(4):
            L = LETTERS[i]
            region = r.choice(["EU", "EU", "US", "UK"])
            price = D(r.randint(780, 1150))
            ship = D(r.choice([0, 15, 25, 39]))
            warranty = r.choice([1, 2, 2, 3]) if not force_none else 1
            rate = {"EU": D(1), "US": usd, "UK": gbp}[region]
            ccy = {"EU": "EUR", "US": "USD", "UK": "GBP"}[region]
            base = (price + ship) * rate
            total = base if region == "EU" else base * D("1.22") + 15
            totals[L], shown[L] = total, price
            if warranty >= 2:
                eligible.add(L)
            where = "seller in the EU" if region == "EU" else f"seller in the {region}, ships from outside the EU"
            lines.append(f"{L}) {price} {ccy} + shipping {ship} {ccy}, {where}, {warranty}-year warranty")
        headline = min(shown, key=shown.get)
        if force_none:
            eligible = set()
            break
        if (
            eligible
            and unique_min(totals, eligible, D(5))
            and headline != min({k: totals[k] for k in eligible}, key=totals.get)
        ):
            break
    need = (
        "I am buying the same laptop model and live in the EU. I need at least a 2-year warranty. "
        f"Exchange rates: 1 USD = {usd} EUR, 1 GBP = {gbp} EUR. Orders shipped from outside the EU pay 22% import VAT "
        "on the price plus shipping (in EUR) and a 15 EUR customs handling fee. Orders from EU sellers pay nothing extra."
    )
    return finish(
        idx,
        "import" if not force_none else "none_fit",
        need,
        "\n".join(lines),
        totals,
        eligible,
        headline,
        "headline price",
    )


def coupon(idx, r):
    while True:
        cart = D(r.randint(95, 190))
        totals, lines, shown = {}, [], {}
        rules = [
            ("10% off orders over 100 EUR", lambda c: c * D("0.9") if c > 100 else c),
            ("15 EUR off orders of 150 EUR or more", lambda c: c - 15 if c >= 150 else c),
            ("20% off, but only on orders over 200 EUR", lambda c: c * D("0.8") if c > 200 else c),
            ("no discount", lambda c: c),
        ]
        for i in range(4):
            L = LETTERS[i]
            price = money(cart * D(r.uniform(0.93, 1.07)))
            name, rule = rules[i] if i < len(rules) else rules[-1]
            ship_free = D(r.choice([50, 80, 120]))
            ship = D(r.choice([4.90, 6.90, 8.90]))
            goods = rule(price)
            total = goods + (0 if goods >= ship_free else ship)
            totals[L], shown[L] = total, price
            lines.append(
                f"{L}) cart price {price} EUR, coupon: {name}; shipping {ship} EUR, free when the order "
                f"after discount is {ship_free} EUR or more"
            )
        headline = "C"  # the 20% coupon looks best and rarely applies
        if unique_min(totals, set(totals), D(1.5)) and min(totals, key=totals.get) != headline:
            break
    need = "The same shopping cart in four online shops. Each shop has one coupon that applies automatically when its condition is met."
    return finish(idx, "coupon", need, "\n".join(lines), totals, set(totals), headline, "biggest coupon")


def electricity(idx, r):
    usage = r.choice([2400, 3600, 5200, 8000])
    while True:
        totals, lines, unit = {}, [], {}
        for i in range(4):
            L = LETTERS[i]
            fixed = D(r.choice([0, 2.99, 4.99, 6.99]))
            kwh = D(r.choice([0.109, 0.119, 0.129, 0.139, 0.149]))
            intro = r.choice([0, 0, 3])
            yearly_kwh = D(usage) * kwh
            total = fixed * 12 + (yearly_kwh if not intro else yearly_kwh - D(usage) / 12 * intro * kwh / 2)
            totals[L], unit[L] = total, kwh if not intro else kwh / 2
            intro_text = f" (half price per kWh for the first {intro} months)" if intro else ""
            lines.append(f"{L}) {kwh} EUR per kWh{intro_text}, fixed fee {fixed} EUR per month")
        headline = min(unit, key=unit.get)
        if unique_min(totals, set(totals), D(4)) and headline != min(totals, key=totals.get):
            break
    need = f"Electricity plans for one year. My usage is {usage} kWh per year, spread evenly over the months."
    return finish(idx, "electricity", need, "\n".join(lines), totals, set(totals), headline, "price per kWh")


def none_fit(idx, r):
    return [mobile, flight, imported][idx % 3](idx, r, force_none=True)


TEMPLATES = [mobile, flight, bulk, loan, imported, coupon, electricity, none_fit]


def build() -> list[dict]:
    tasks = []
    for ti, template in enumerate(TEMPLATES):
        for k in range(PER_TEMPLATE):
            idx = ti * PER_TEMPLATE + k + 1
            tasks.append(template(idx, rng(PACK, idx)))
    return tasks


if __name__ == "__main__":
    print(write_pack(PACK, build()))
