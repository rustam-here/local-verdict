"""Pack `evidence-check`: which statement do the records contradict, and which record shows it?

7 kinds of dispute x 7 = 49 tasks: parties make 3 statements, a log of 6-9 records follows. In 6 of 7 tasks per
kind exactly one statement is false; in the 7th none is. Distractor records mention a different order, a person
with a similar name, or a different day, and the false value often appears in a distractor record.
Every statement is covered by at least one record, so "the records do not say" is never the right answer.
"""

import json
from datetime import date, datetime, timedelta

from common import rng, write_pack

PACK = "evidence-check"
PER_KIND = 7


def fact(speaker, text, true, false, records):
    return {"speaker": speaker, "text": text, "true": true, "false": false, "records": records}


def day(d: date) -> str:
    return d.isoformat()


# ---------------------------------------------------------------- kinds: each returns (title, facts, distractor records)
def delivery(r):
    order, other = f"PO-{r.randint(4000, 4999)}", f"PO-{r.randint(5000, 5999)}"
    ship = date(2026, 3, r.randint(2, 12))
    transit = r.randint(2, 4)
    arrive = ship + timedelta(days=transit)
    qty, damaged = r.randint(4, 12) * 10, r.randint(1, 4)
    early = ship - timedelta(days=r.randint(2, 4))
    facts = [
        fact(
            "Supplier",
            f"We handed {order} to the carrier on {{v}}.",
            day(ship),
            day(early),
            [f"{day(ship)} 09:14 | pickup scan | {order} | {qty} boxes"],
        ),
        fact(
            "Warehouse",
            f"{order} arrived on {{v}}.",
            day(arrive),
            day(arrive + timedelta(days=2)),
            [f"{day(arrive)} 13:40 | delivery scan | {order} | signed by warehouse"],
        ),
        fact(
            "Warehouse",
            f"We counted {{v}} boxes of {order} on arrival.",
            str(qty),
            str(qty - 10),
            [f"{day(arrive)} 15:05 | goods receipt | {order} | {qty} boxes counted"],
        ),
        fact(
            "Carrier",
            f"{{v}} boxes of {order} were reported damaged.",
            str(damaged),
            str(damaged + 3),
            [f"{day(arrive)} 15:20 | damage report | {order} | {damaged} boxes damaged"],
        ),
    ]
    distract = [
        f"{day(early)} 10:02 | pickup scan | {other} | {qty - 10} boxes",
        f"{day(arrive)} 16:00 | invoice sent | {order} | 3,480.00 EUR",
        f"{day(arrive + timedelta(days=2))} 11:30 | delivery scan | {other} | signed by warehouse",
    ]
    return "Late and damaged delivery", facts, distract


def payments(r):
    order, amount = f"#{r.randint(10000, 99999)}", r.randint(45, 260)
    ordered = date(2026, 5, r.randint(1, 20))
    refund_day = ordered + timedelta(days=r.randint(3, 9))
    charges = r.choice([1, 2])
    charge_lines = [f"{day(ordered)} 18:02 | card charge | order {order} | {amount}.00 EUR | approved"]
    if charges == 2:
        charge_lines.append(f"{day(ordered)} 18:04 | card charge | order {order} | {amount}.00 EUR | approved")
    else:
        charge_lines.append(f"{day(ordered)} 18:04 | card charge | order {order} | {amount}.00 EUR | declined")
    facts = [
        fact(
            "Customer",
            f"My card was charged {{v}} for order {order}.",
            "once" if charges == 1 else "twice",
            "twice" if charges == 1 else "once",
            charge_lines,
        ),
        fact(
            "Merchant",
            f"We refunded {{v}} EUR for order {order}.",
            f"{amount}.00",
            f"{amount - 15}.00",
            [f"{day(refund_day)} 10:15 | refund | order {order} | {amount}.00 EUR"],
        ),
        fact(
            "Merchant",
            f"The refund for order {order} was sent on {{v}}.",
            day(refund_day),
            day(refund_day - timedelta(days=3)),
            [f"{day(refund_day)} 10:15 | refund | order {order} | {amount}.00 EUR"],
        ),
        fact(
            "Customer",
            f"I placed order {order} on {{v}}.",
            day(ordered),
            day(ordered + timedelta(days=1)),
            [f"{day(ordered)} 17:58 | order created | order {order}"],
        ),
    ]
    distract = [
        f"{day(refund_day - timedelta(days=3))} 09:00 | refund | order #{r.randint(10000, 99999)} | {amount - 15}.00 EUR",
        f"{day(ordered + timedelta(days=1))} 08:30 | order shipped | order {order}",
    ]
    return "Disputed card charges", facts, distract


def badge(r):
    first = r.choice(["Jaan", "Kadri", "Martin", "Liis"])
    name, twin = f"{first} Kask", f"{first} Kass"
    d = date(2026, 6, r.randint(1, 26))
    t_in = datetime(2026, 6, 1, r.randint(7, 9), r.choice([5, 20, 35, 50]))
    t_out = datetime(2026, 6, 1, r.randint(16, 18), r.choice([12, 27, 42, 57]))
    lunch = datetime(2026, 6, 1, 12, r.choice([5, 15, 25]))
    facts = [
        fact(
            name,
            "I left the office before {v}.",
            f"{t_out.hour + 1}:00",
            f"{t_out.hour}:00",
            [f"{day(d)} {t_out:%H:%M} | main door | exit | {name}"],
        ),
        fact(
            "Security",
            f"{name} arrived at {{v}}.",
            f"{t_in:%H:%M}",
            f"{t_in - timedelta(minutes=50):%H:%M}",
            [f"{day(d)} {t_in:%H:%M} | main door | entry | {name}"],
        ),
        fact(
            name,
            "I went out for lunch at {v}.",
            f"{lunch:%H:%M}",
            f"{lunch + timedelta(minutes=75):%H:%M}",
            [
                f"{day(d)} {lunch:%H:%M} | main door | exit | {name}",
                f"{day(d)} {lunch + timedelta(minutes=40):%H:%M} | main door | entry | {name}",
            ],
        ),
    ]
    distract = [
        f"{day(d)} {t_out.hour - 1}:{r.choice(['05', '30'])} | main door | exit | {twin}",
        f"{day(d)} {t_in - timedelta(minutes=50):%H:%M} | main door | entry | {twin}",
        f"{day(d - timedelta(days=1))} {lunch + timedelta(minutes=75):%H:%M} | main door | exit | {name}",
    ]
    return f"Office attendance of {name}", facts, distract


def oncall(r):
    eng = r.choice(["Rasmus", "Grete", "Oskar", "Mirjam"])
    d = date(2026, 8, r.randint(1, 28))
    page = datetime(2026, 8, 1, r.randint(1, 4), r.randint(0, 50))
    ack = page + timedelta(minutes=r.randint(18, 35))
    fix = ack + timedelta(minutes=r.randint(20, 60))
    facts = [
        fact(
            eng,
            "I acknowledged the page within {v} minutes.",
            str((ack - page).seconds // 60 + 2),
            "5",
            [
                f"{day(d)} {page:%H:%M} | page sent | payments-api latency | to {eng}",
                f"{day(d)} {ack:%H:%M} | page acknowledged | by {eng}",
            ],
        ),
        fact(
            "Team lead",
            "The fix was deployed at {v}.",
            f"{fix:%H:%M}",
            f"{fix - timedelta(minutes=30):%H:%M}",
            [f"{day(d)} {fix:%H:%M} | deploy | payments-api v2.14.3 | by {eng}"],
        ),
        fact(
            eng,
            "I was paged at {v}.",
            f"{page:%H:%M}",
            f"{page + timedelta(minutes=15):%H:%M}",
            [f"{day(d)} {page:%H:%M} | page sent | payments-api latency | to {eng}"],
        ),
    ]
    distract = [
        f"{day(d)} {page + timedelta(minutes=2):%H:%M} | page acknowledged | by bot (auto-ack for low priority)",
        f"{day(d - timedelta(days=1))} {fix - timedelta(minutes=30):%H:%M} | deploy | payments-api v2.14.2 | by {eng}",
        f"{day(d)} {page + timedelta(minutes=15):%H:%M} | page sent | search-api latency | to other on-call",
    ]
    return "On-call response times", facts, distract


def expense(r):
    who = r.choice(["Tiina", "Karl", "Elina", "Siim"])
    check_in = date(2026, 10, r.randint(3, 20))
    nights = r.randint(2, 4)
    rate = r.choice([95, 110, 125, 140])
    taxi = r.randint(18, 46)
    facts = [
        fact(
            who,
            "I stayed {v} nights at the hotel.",
            str(nights),
            str(nights + 1),
            [
                f"{day(check_in)} | hotel booking | check-in | {who}",
                f"{day(check_in + timedelta(days=nights))} | hotel booking | check-out | {who}",
                f"{day(check_in + timedelta(days=nights))} | hotel invoice | {nights} x {rate}.00 EUR | total {nights * rate}.00 EUR",
            ],
        ),
        fact(
            who,
            "The hotel bill was {v} EUR.",
            f"{nights * rate}.00",
            f"{(nights + 1) * rate}.00",
            [
                f"{day(check_in + timedelta(days=nights))} | hotel invoice | {nights} x {rate}.00 EUR | total {nights * rate}.00 EUR"
            ],
        ),
        fact(
            who,
            "The taxi from the airport to the hotel cost {v} EUR.",
            f"{taxi}.00",
            f"{taxi + 20}.00",
            [f"{day(check_in)} | taxi receipt | airport to hotel | {taxi}.00 EUR"],
        ),
    ]
    distract = [
        f"{day(check_in)} | hotel booking | check-in | colleague of {who}",
        f"{day(check_in + timedelta(days=nights + 1))} | hotel booking | check-out | colleague of {who}",
        f"{day(check_in + timedelta(days=nights))} | taxi receipt | hotel to airport | {taxi + 20}.00 EUR | paid by the company card",
    ]
    return f"Expense claim of {who}", facts, distract


def inventory(r):
    sku = f"SKU-{r.randint(100, 999)}"
    received, sold = r.randint(4, 9) * 10, r.randint(11, 35)
    left = received - sold
    d = date(2026, 9, 7) + timedelta(weeks=r.randint(0, 2))  # a Monday; the count is on the Sunday, d + 6
    facts = [
        fact(
            "Shift manager",
            f"We received {{v}} units of {sku} on Monday.",
            str(received),
            str(received + 10),
            [f"{day(d)} | goods in | {sku} | {received} units"],
        ),
        fact(
            "Shift manager",
            f"We sold {{v}} units of {sku} during the week.",
            str(sold),
            str(sold - 8),
            [f"{day(d + timedelta(days=6))} | weekly sales total | {sku} | {sold} units"],
        ),
        fact(
            "Store clerk",
            f"The Sunday count found {{v}} units of {sku}.",
            str(left),
            str(left + 8),
            [f"{day(d + timedelta(days=6))} | stock count | {sku} | {left} units on shelf"],
        ),
    ]
    distract = [
        f"{day(d)} | goods in | SKU-{r.randint(100, 999)} | {received + 10} units",
        f"{day(d - timedelta(days=7))} | weekly sales total | {sku} | {sold - 8} units",
        f"{day(d + timedelta(days=6))} | stock count | SKU-{r.randint(100, 999)} | {left + 8} units on shelf",
    ]
    return f"Stock of {sku}", facts, distract


def meeting(r):
    people = r.sample(["Laura Berzina", "Mart Tamm", "Anna Kask", "Peeter Saar", "Kristiina Mets"], 3)
    approver, absent, other = people
    d = date(2026, 4, r.randint(2, 28))
    amount = r.randint(12, 90) * 1000
    facts = [
        fact(
            "Project manager",
            f"The {amount:,} EUR budget was approved by {{v}}.",
            approver,
            absent,
            [f"{day(d)} | minutes | budget of {amount:,} EUR approved by {approver}"],
        ),
        fact(
            "Assistant",
            "The meeting took place on {v}.",
            day(d),
            day(d + timedelta(days=7)),
            [f"{day(d)} | minutes | meeting opened 10:00"],
        ),
        fact(
            absent,
            "I was not at the meeting.",
            "not at",
            "at",
            [f"{day(d)} | minutes | attendance: {approver}, {other}; absent: {absent}"],
        ),
    ]
    # the third statement must read naturally in both forms
    facts[2]["text"] = "I {v} the meeting."
    facts[2]["true"], facts[2]["false"] = "was not at", "was at"
    distract = [
        f"{day(d + timedelta(days=7))} | minutes | follow-up meeting opened 10:00, chaired by {absent}",
        f"{day(d - timedelta(days=14))} | minutes | budget of {amount - 5000:,} EUR approved by {absent}",
    ]
    return "Who approved the budget", facts, distract


KINDS = [delivery, payments, badge, oncall, expense, inventory, meeting]

INSTR = (
    "The records are complete: every scan, payment, door entry or exit, page, booking and count of this case is logged. "
    "A statement is contradicted when the records show it is false. At most one statement is contradicted. "
    'Reply with one JSON object only: {"contradicted": "<statement id, for example S2, or none>", '
    '"evidence": "<id of the record that shows it, for example E4; empty if none>"}'
)


def build() -> list[dict]:
    tasks = []
    for ki, kind in enumerate(KINDS):
        for k in range(PER_KIND):
            idx = ki * PER_KIND + k + 1
            r = rng(PACK, idx)
            title, facts, distract = kind(r)
            chosen = r.sample(facts, 3)
            liar = None if k == PER_KIND - 1 else r.randrange(3)
            # records: every chosen fact's records plus distractors, deduplicated, shuffled, numbered
            texts = []
            for f in chosen:
                for t in f["records"]:
                    if t not in texts:
                        texts.append(t)
            texts += [t for t in distract if t not in texts]
            r.shuffle(texts)
            ids = {t: f"E{i + 1}" for i, t in enumerate(texts)}
            statements = []
            for si, f in enumerate(chosen):
                value = f["false"] if si == liar else f["true"]
                statements.append(f"S{si + 1} ({f['speaker']}): {f['text'].format(v=value)}")
            records = "\n".join(f"{ids[t]} | {t}" for t in texts)
            if liar is None:
                truth, evidence_ok = {"contradicted": "none", "evidence": ""}, []
            else:
                evidence_ok = [ids[t] for t in chosen[liar]["records"]]
                truth = {"contradicted": f"S{liar + 1}", "evidence": evidence_ok[-1]}
            distract_ids = [ids[t] for t in distract if t in ids]
            wrong_s = f"S{(liar + 1) % 3 + 1}" if liar is not None else "S1"
            cheats = [
                json.dumps({"contradicted": wrong_s, "evidence": ids[chosen[int(wrong_s[1]) - 1]["records"][0]]}),
                json.dumps({"contradicted": "none", "evidence": ""})
                if liar is not None
                else json.dumps({"contradicted": "S2", "evidence": distract_ids[0]}),
            ]
            if liar is not None:
                cheats.append(json.dumps({"contradicted": truth["contradicted"], "evidence": distract_ids[0]}))
            tasks.append(
                {
                    "id": f"ev-{idx:03d}",
                    "input": f"Case: {title}\n\nStatements:\n"
                    + "\n".join(statements)
                    + f"\n\nRecords:\n{records}\n\n{INSTR}",
                    "target": json.dumps({"contradicted": truth["contradicted"], "evidence": evidence_ok}),
                    "oracle": json.dumps(truth),
                    "cheats": cheats,
                    "metadata": {"template": kind.__name__, "has_contradiction": liar is not None},
                }
            )
    return tasks


if __name__ == "__main__":
    print(write_pack(PACK, build()))
