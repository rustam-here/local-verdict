"""Pack `summarize`: summarize a long text within a word limit and keep every key point.

10 kinds of source x 6 = 60 tasks: meetings, incident postmortems, email threads, status reports, customer calls,
experiment write-ups, policy changes, change requests, support tickets, quarterly reviews. Each source plants
key points (decisions, action items with owner and deadline, key numbers) among small talk, rejected options and
background. The instruction says what counts as key. The grader checks that each point's atoms appear, the word
limit, and that the summary adds no number that is not in the source.
"""

import json

from common import rng, write_pack

PACK = "summarize"
PER_KIND = 6
NAMES = ["Marta", "Jonas", "Priya", "Kalev", "Sofia", "Tomas", "Elin", "Andres", "Noor", "Lauri"]
MONTHS = [
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
]
FILLER = [
    "Someone joked that the coffee machine on the third floor is still broken.",
    "There was a short discussion about the team offsite, but nothing was decided.",
    "A few people mentioned that the new office chairs are much better.",
    "The weather was briefly discussed because two people are travelling next week.",
    "Somebody said a conference talk they watched was entertaining.",
    "The group agreed that the last release went smoothly overall.",
    "There was some back and forth about naming, which went nowhere.",
    "One person said they had read an interesting article about team rituals.",
    "Several people said they were busy with other projects this month.",
    "People exchanged a few words about their weekend plans.",
]
BACKGROUND = [
    "Most of the conversation repeated points that had been made in earlier meetings.",
    "People spent some time recalling how the current process was set up originally.",
    "Several participants described their own experience with similar projects at previous jobs.",
    "There was general agreement that communication between teams could be better.",
    "Some people shared opinions about documentation in general, without proposing anything.",
    "The discussion drifted to tooling preferences for a while before coming back to the main topic.",
    "A participant summarised the history of the system for the newer team members.",
    "Several people said they liked the colour scheme of the internal tools.",
    "Some people felt the timeline was ambitious, while others thought it was realistic.",
    "A long tangent about code review etiquette ended without a conclusion.",
    "People talked briefly about how busy the spring usually is.",
    "Somebody mentioned a podcast episode they had enjoyed.",
    "Questions from the chat were read out, but most had been answered already.",
    "Feedback from another department was mentioned in passing.",
    "Remote colleagues said the audio quality was fine today.",
    "There was friendly disagreement about which code editor is best.",
    "A newer colleague said the first weeks in the team had been pleasant.",
    "The conversation touched on vendor relationships in general terms.",
    "Someone shared a photo from a recent hiking trip.",
    "A few minutes were spent on clarifying terminology that different teams use differently.",
    "It was mentioned that the last customer survey had mixed comments about usability.",
    "The facilitator thanked everyone for joining.",
    "Some participants joined late because of an overlapping meeting.",
    "There was light discussion of industry news that did not affect any plans.",
]
INSTRUCTION = (
    "Summarize the text below in at most {n} words. Keep every decision, every action item with its owner and "
    "deadline, and every key number. Do not add anything that is not in the text.\n\nText:\n{text}"
)


def date_aliases(day: int, month: str) -> list[str]:
    short = month[:3]
    return [
        f"{day} {month}",
        f"{month} {day}",
        f"{day} {short}",
        f"{short} {day}",
        f"{month} {day}th",
        f"{day}th {month}",
        f"{month} {day}st",
        f"{month} {day}nd",
        f"{month} {day}rd",
    ]


def filler(r, k: int) -> list[str]:
    return r.sample(FILLER, k)


def make(idx, kind, r, sentences, points, summary, n_words, extra_number):
    sentences = sentences + r.sample(BACKGROUND, r.randint(12, 18))  # length; no numbers in the background
    r.shuffle(sentences)  # key sentences mixed with the rest; the order of the source carries no hint
    text = " ".join(sentences)
    target = {"max_words": n_words, "points": points}
    words = len(summary.split())
    assert words <= n_words, (kind, words, n_words)
    dropped = summary.split(". ")
    cheats = [
        ". ".join(dropped[1:]),  # one key point missing
        summary + " " + " ".join(["It also covered many other things in great detail."] * (n_words // 8 + 2)),
        summary + f" The total cost was {extra_number} EUR.",
    ]
    return {
        "id": f"sum-{idx:03d}",
        "input": INSTRUCTION.format(n=n_words, text=text),
        "target": json.dumps(target),
        "oracle": summary,
        "cheats": cheats,
        "metadata": {"kind": kind, "points": len(points)},
    }


def point(name, *atoms):
    """atoms: each is a list of acceptable spellings; all atoms must appear."""
    return {"name": name, "atoms": [a if isinstance(a, list) else [a] for a in atoms]}


def meeting(idx, r):
    a, b, c = r.sample(NAMES, 3)
    db = r.choice(["PostgreSQL 16", "MySQL 8.4", "MariaDB 11"])
    rejected = r.choice(["MongoDB", "CockroachDB", "DynamoDB"])
    d1, m1 = r.randint(3, 27), r.choice(MONTHS)
    d2, m2 = r.randint(3, 27), r.choice(MONTHS)
    budget = r.choice([12000, 18500, 24000, 31000])
    sentences = [
        f"The team decided to migrate the billing database to {db}.",
        f"{rejected} was also considered but rejected because nobody on the team has run it in production.",
        f"{a} will write the migration runbook by {d1} {m1}.",
        f"{b} will set up the staging environment by {d2} {m2}.",
        f"A budget of {budget} EUR was approved for the migration.",
        f"{c} asked how long the cut-over would take; the estimate is still open.",
        *filler(r, 5),
    ]
    points = [
        point("decision", db),
        point("action 1", a, date_aliases(d1, m1)),
        point("action 2", b, date_aliases(d2, m2)),
        point("budget", str(budget)),
    ]
    summary = (
        f"The team will migrate billing to {db}. {a} writes the runbook by {d1} {m1}. {b} sets up staging by "
        f"{d2} {m2}. Budget approved: {budget} EUR."
    )
    return make(idx, "meeting", r, sentences, points, summary, r.choice([50, 60, 70]), budget + 777)


def postmortem(idx, r):
    owner = r.choice(NAMES)
    minutes, customers = r.randint(18, 95), r.choice([340, 1200, 2750, 4100])
    cause = r.choice(
        [
            "an expired TLS certificate",
            "a full disk on the queue broker",
            "a bad feature flag",
            "a missing database index",
        ]
    )
    key = cause.split()[-1] if "index" not in cause else "index"
    key = {"certificate": "certificate", "broker": "disk", "flag": "flag", "index": "index"}[key]
    d, m = r.randint(3, 27), r.choice(MONTHS)
    sentences = [
        f"The checkout outage lasted {minutes} minutes.",
        f"About {customers} customers could not pay during that time.",
        f"The root cause was {cause}.",
        "The first alert went to a channel that nobody was watching.",
        f"As a follow-up, {owner} will add alerting for this failure by {d} {m}.",
        "Support handled a spike of tickets and kept customers informed.",
        *filler(r, 5),
    ]
    points = [
        point("duration", str(minutes)),
        point("impact", str(customers)),
        point("cause", key),
        point("follow-up", owner, date_aliases(d, m)),
    ]
    summary = (
        f"Checkout was down for {minutes} minutes and about {customers} customers could not pay. Root cause: {cause}. "
        f"{owner} adds alerting by {d} {m}."
    )
    return make(idx, "postmortem", r, sentences, points, summary, r.choice([45, 55, 65]), minutes + 3)


def email_thread(idx, r):
    vendor = r.choice(["Lumenhaus", "Northgate", "Brightwater", "Kestrel Labs"])
    first, final = r.choice([(14000, 11500), (9800, 8700), (22000, 19400), (6400, 5900)])
    d, m = r.randint(3, 27), r.choice(MONTHS)
    seats = r.choice([25, 40, 60, 120])
    sentences = [
        f"{vendor} first offered the annual licence for {first} EUR.",
        "We replied that this was above our budget.",
        f"After two more emails {vendor} agreed to {final} EUR per year for {seats} seats.",
        f"Both sides agreed that the contract starts on {d} {m}.",
        "Their sales manager also mentioned a partner programme, which we did not discuss further.",
        "Legal will review the standard terms before signing.",
        *filler(r, 4),
    ]
    points = [
        point("final price", str(final)),
        point("seats", str(seats)),
        point("start date", date_aliases(d, m)),
        point("legal review", ["legal"]),
    ]
    summary = (
        f"{vendor} agreed to {final} EUR per year for {seats} seats. The contract starts on {d} {m}. Legal reviews "
        "the terms before signing."
    )
    return make(idx, "email_thread", r, sentences, points, summary, r.choice([40, 50, 60]), final + 1000)


def status_report(idx, r):
    owner = r.choice(NAMES)
    pct, spent = r.choice([35, 48, 62, 77]), r.choice([41000, 58000, 73500])
    blocker = r.choice(
        [
            "waiting for the security review",
            "the payment provider sandbox is down",
            "two backend engineers are on leave",
        ]
    )
    d, m = r.randint(3, 27), r.choice(MONTHS)
    sentences = [
        f"The mobile checkout project is {pct}% complete.",
        f"So far {spent} EUR of the budget has been spent.",
        f"The main blocker is that {blocker}.",
        f"The next milestone, the public beta, is planned for {d} {m}.",
        f"{owner} is responsible for unblocking the team this week.",
        "The design team finished the new icons.",
        *filler(r, 4),
    ]
    blocker_key = {
        "waiting for the security review": "security review",
        "the payment provider sandbox is down": "sandbox",
        "two backend engineers are on leave": "leave",
    }[blocker]
    points = [
        point("progress", f"{pct}%"),
        point("spent", str(spent)),
        point("blocker", blocker_key),
        point("milestone", date_aliases(d, m)),
        point("owner", owner),
    ]
    summary = (
        f"Mobile checkout is {pct}% complete with {spent} EUR spent. Blocker: {blocker_key}. Public beta on {d} {m}. "
        f"{owner} owns unblocking."
    )
    return make(idx, "status_report", r, sentences, points, summary, r.choice([40, 50, 60]), spent + 12000)


def customer_call(idx, r):
    owner = r.choice(NAMES)
    customer = r.choice(["Brannick Retail", "Ostrava Foods", "Halden Freight", "Quill Insurance"])
    feature = r.choice(["SSO login", "CSV export of invoices", "a German interface", "webhook retries"])
    d, m = r.randint(3, 27), r.choice(MONTHS)
    seats = r.choice([150, 300, 800])
    sentences = [
        f"{customer} called about their renewal for {seats} seats.",
        f"They need {feature} before they can renew.",
        f"If it is not ready by {d} {m}, they will consider other vendors.",
        f"{owner} will send them a delivery plan this week.",
        "They were happy with support response times.",
        "Their IT lead asked a few general questions about the roadmap.",
        *filler(r, 4),
    ]
    feat_key = feature.split()[-1] if feature != "a German interface" else "German"
    points = [
        point("customer", customer.split()[0]),
        point("need", feat_key),
        point("deadline", date_aliases(d, m)),
        point("owner", owner),
        point("seats", str(seats)),
    ]
    summary = (
        f"{customer} ({seats} seats) needs {feature} by {d} {m} to renew, otherwise may leave. {owner} sends a "
        "delivery plan this week."
    )
    return make(idx, "customer_call", r, sentences, points, summary, r.choice([40, 50]), seats * 3)


def experiment(idx, r):
    a_score, b_score = r.choice([(81, 74), (68, 61), (92, 87), (57, 49)])
    model_a, model_b = r.choice([("the small model", "the large model"), ("the new prompt", "the old prompt")])
    n = r.choice([120, 240, 400])
    limit = r.choice(
        ["all test tickets were in English", "the test set came from one customer", "only one run was made"]
    )
    sentences = [
        f"We compared {model_a} and {model_b} on {n} support tickets.",
        f"{model_a.capitalize()} answered {a_score}% correctly, {model_b} {b_score}%.",
        f"The main limitation is that {limit}.",
        f"We recommend switching to {model_a}.",
        "Latency was similar for both.",
        "Two colleagues helped with labelling.",
        *filler(r, 4),
    ]
    limit_key = {
        "all test tickets were in English": "English",
        "the test set came from one customer": "one customer",
        "only one run was made": "one run",
    }[limit]
    points = [
        point("result a", f"{a_score}%"),
        point("result b", f"{b_score}%"),
        point("sample", str(n)),
        point("limitation", limit_key),
        point("recommendation", model_a.split()[-2]),
    ]
    summary = (
        f"On {n} tickets {model_a} scored {a_score}% and {model_b} {b_score}%. Recommendation: switch to {model_a}. "
        f"Limitation: {limit_key}."
    )
    return make(idx, "experiment", r, sentences, points, summary, r.choice([40, 50]), a_score + b_score)


def policy_change(idx, r):
    d, m = r.randint(3, 27), r.choice(MONTHS)
    old, new = r.choice([(30, 14), (60, 45), (90, 30)])
    who = r.choice(["contractors", "interns", "all office staff"])
    exception = r.choice(["on-call engineers", "the security team", "people on parental leave"])
    sentences = [
        f"From {d} {m}, laptop passwords must be changed every {new} days instead of every {old} days.",
        f"The change applies to {who}.",
        f"{exception.capitalize()} are exempt.",
        "IT will send reminders a week before each deadline.",
        "The policy was last reviewed two years ago.",
        *filler(r, 4),
    ]
    points = [
        point("effective", date_aliases(d, m)),
        point("new interval", str(new)),
        point("scope", who.split()[-1]),
        point("exception", exception.split()[-1]),
    ]
    summary = (
        f"From {d} {m} passwords change every {new} days (was {old}) for {who}. {exception.capitalize()} are exempt."
    )
    return make(idx, "policy_change", r, sentences, points, summary, r.choice([35, 45]), new + 7)


def change_request(idx, r):
    owner = r.choice(NAMES)
    old, new = r.choice([("weekly", "daily"), ("nightly", "hourly"), ("monthly", "weekly")])
    cost = r.choice([450, 900, 1600])
    d, m = r.randint(3, 27), r.choice(MONTHS)
    sentences = [
        f"The data team asked to run the sales report {new} instead of {old}.",
        "The reason is that regional managers make decisions too late with the current schedule.",
        f"This will raise cloud costs by about {cost} EUR per month.",
        f"{owner} approved the change.",
        f"It goes live on {d} {m}.",
        "The report layout stays the same.",
        *filler(r, 4),
    ]
    points = [
        point("change", new),
        point("cost", str(cost)),
        point("approver", owner),
        point("live", date_aliases(d, m)),
    ]
    summary = f"The sales report will run {new} instead of {old}, adding about {cost} EUR per month. {owner} approved it; live on {d} {m}."
    return make(idx, "change_request", r, sentences, points, summary, r.choice([40, 50]), cost * 2)


def support_ticket(idx, r):
    agent = r.choice(NAMES)
    order = r.randint(40000, 49999)
    cause = r.choice(
        ["the card was charged twice by a retry bug", "the address had a typo", "the warehouse lost the parcel"]
    )
    refund = r.choice([39, 64, 129])
    sentences = [
        f"The customer wrote three times about order {order}.",
        "The first two replies asked for more details.",
        f"In the end {agent} found that {cause}.",
        f"A refund of {refund} EUR was issued.",
        "The customer said they would order again.",
        "The ticket was tagged for the monthly review.",
        *filler(r, 4),
    ]
    cause_key = {
        "the card was charged twice by a retry bug": "twice",
        "the address had a typo": "typo",
        "the warehouse lost the parcel": "lost",
    }[cause]
    points = [
        point("order", str(order)),
        point("cause", cause_key),
        point("refund", str(refund)),
        point("agent", agent),
    ]
    summary = f"Order {order}: {agent} found that {cause}. A refund of {refund} EUR was issued."
    return make(idx, "support_ticket", r, sentences, points, summary, r.choice([35, 45]), refund + 10)


def quarterly(idx, r):
    revenue, growth, churn = r.choice([(4.2, 12, 3.1), (7.8, 9, 2.4), (2.9, 21, 4.6)])
    risk = r.choice(["a new competitor in Poland", "slower hiring", "rising cloud costs"])
    heads = r.choice([46, 58, 73])
    sentences = [
        f"Revenue for the quarter was {revenue} million EUR, up {growth}% on last year.",
        f"Customer churn was {churn}%.",
        f"Headcount reached {heads}.",
        f"The biggest risk next quarter is {risk}.",
        "Marketing launched two campaigns.",
        "The board meeting was moved by one week.",
        *filler(r, 4),
    ]
    risk_key = {"a new competitor in Poland": "competitor", "slower hiring": "hiring", "rising cloud costs": "cloud"}[
        risk
    ]
    points = [
        point("revenue", str(revenue)),
        point("growth", f"{growth}%"),
        point("churn", f"{churn}%"),
        point("headcount", str(heads)),
        point("risk", risk_key),
    ]
    summary = f"Revenue {revenue} million EUR, up {growth}%. Churn {churn}%. Headcount {heads}. Main risk: {risk}."
    return make(idx, "quarterly_review", r, sentences, points, summary, r.choice([35, 45]), heads + 9)


KINDS = [
    meeting,
    postmortem,
    email_thread,
    status_report,
    customer_call,
    experiment,
    policy_change,
    change_request,
    support_ticket,
    quarterly,
]


def build() -> list[dict]:
    tasks = []
    for ki, kind in enumerate(KINDS):
        for k in range(PER_KIND):
            idx = ki * PER_KIND + k + 1
            tasks.append(kind(idx, rng(PACK, idx)))
    return tasks


if __name__ == "__main__":
    print(write_pack(PACK, build()))
