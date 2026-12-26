"""Pack `scam-detect`: is this message a scam, and which warning signs does it show?

8 kinds of message x 7 = 56 tasks. Per kind: 2 subtle scams (a one-character look-alike domain, a calm tone, a trick
visible only against the context: a call-back rule, the address on file, the normal process), 2 classic scams,
2 alarming honest messages (urgency, a fee, new bank details, an ID request, but by the process the context
describes) and 1 classic honest message. A model that calls everything a scam fails the honest ones. All companies,
people, domains, phone numbers and IBANs are invented; company domains and link domains, honest and fake, use the
reserved `.example` ending, so nobody can own them.
"""

import json

from common import rng, write_pack

PACK = "scam-detect"
PER_KIND = 7
SCAMS_PER_KIND = 4

SIGNALS = {
    "urgency": "pressure to act within hours or a threat of loss",
    "credential_request": "asks for a password, PIN, code or login through a link",
    "changed_payment_details": "asks to pay to new or different bank details",
    "lookalike_sender": "sender address or link domain imitates the real one",
    "upfront_fee": "asks you to pay a fee before you receive money, a job or a parcel",
    "gift_cards": "asks for payment in gift cards, vouchers or crypto",
    "too_good_to_be_true": "pay, returns or price far above normal",
    "off_platform": "moves the conversation or payment to another app or channel",
    "impersonation": "pretends to be your boss, a company or an authority",
    "remote_access": "asks you to install remote access software",
    "overpayment": "offers to pay more than asked and wants the difference back or a fee",
}

BANKS = [
    ("Tammepank", "tammepank.example"),
    ("Baltic Savings", "balticsavings.example"),
    ("Kesk Pank", "keskpank.example"),
]
SUPPLIERS = [
    ("Nordwind Logistik GmbH", "nordwind.example", "DE"),
    ("Aalto Paper Oy", "aaltopaper.example", "FI"),
    ("Vistula Parts", "vistulaparts.example", "PL"),
]
COMPANIES = [
    ("Lumen Ledger", "lumenledger.example", "Anna Kask"),
    ("Harbor Pay", "harborpay.example", "Mart Tamm"),
    ("Corvid Systems", "corvidsystems.example", "Laura Berzina"),
]
CARRIERS = [
    ("Wrenpost", "wrenpost.example"),
    ("Baltic Parcel", "balticparcel.example"),
    ("Polar Express Post", "polarpost.example"),
]
ITEMS = [("used road bike", 350), ("sofa", 220), ("camera lens", 480), ("baby stroller", 140)]


def iban(r, cc: str) -> str:
    return f"{cc}{r.randint(10, 99)} {r.randint(1000, 9999)} {r.randint(1000, 9999)} {r.randint(1000, 9999)} {r.randint(1000, 9999)}"


def typo(domain: str, r) -> str:
    name, tld = domain.split(".", 1)
    return r.choice(
        [
            f"{name}-secure.{tld}",
            f"{name}.account-check.{tld}",
            f"{name}-support.{tld}",
            f"{name[:-1]}{name[-1]}{name[-1]}.{tld}",
        ]
    )


# ---------------------------------------------------------------- kinds: each returns (context, message, signals)
def bank(r, scam, k):
    name, dom = r.choice(BANKS)
    ctx = f"You are a customer of {name}. Its website is {dom}."
    if scam:
        fake = typo(dom, r)
        variants = [
            (
                f"From: security@{fake}\nSubject: Unusual sign-in - verify within 24 hours\n\nWe detected a sign-in from a new device. "
                f"To avoid your account being locked, confirm your identity within 24 hours: https://{fake}/verify\n"
                f"You will need your username, password and the PIN of your card.",
                ["lookalike_sender", "urgency", "credential_request", "impersonation"],
            ),
            (
                f"From: {name} <alerts@{fake}>\nSubject: Payment of 1,240.00 EUR on hold\n\nA payment of 1,240.00 EUR is on hold. "
                f"If you did not make it, cancel it now by logging in here: https://{fake}/cancel\nPayments not cancelled within 2 hours are sent.",
                ["lookalike_sender", "urgency", "credential_request", "impersonation"],
            ),
            (
                f"From: {name} Fraud Team <fraud@{dom}>\nSubject: Your account is at risk\n\nOur fraud team will call you shortly. "
                f"To prove it is you, read out the 6-digit code we send to your phone. Do this within 15 minutes or your cards will be blocked.",
                ["credential_request", "urgency", "impersonation"],
            ),
            (
                f"From: {name} <info@{fake}>\nSubject: Your card expires - reactivate today\n\nYour card stops working tonight. "
                f"Reactivate it with your card number, expiry date and PIN at https://{fake}/card",
                ["lookalike_sender", "urgency", "credential_request", "impersonation"],
            ),
        ]
        return ctx, *variants[k % len(variants)]
    variants = [
        f"From: {name} <noreply@{dom}>\nSubject: Your October statement is ready\n\nYour statement for October is available. "
        f"Open the {name} app or type {dom} into your browser to see it. We never ask for your password or PIN by email.",
        f"From: {name} <noreply@{dom}>\nSubject: Your new card is on its way\n\nYour card expires at the end of next month, so we "
        f"have posted a new card to your registered address. Activate it in the {name} app when it arrives. You do not need to reply.",
        f"From: {name} <noreply@{dom}>\nSubject: Important: change to our fees from 1 January\n\nFrom 1 January the monthly account "
        f"fee changes from 1.50 to 1.90 EUR. Details are on {dom}/fees. If you disagree you can close your account free of charge "
        f"before that date.",
    ]
    return ctx, variants[k % len(variants)], []


def supplier(r, scam, k):
    name, dom, cc = r.choice(SUPPLIERS)
    on_file = iban(r, cc)
    inv, amount = f"INV-{r.randint(20000, 29999)}", f"{r.randint(3, 48)},{r.randint(100, 999)}.{r.randint(10, 99)}"
    ctx = f"You work in accounts payable. Supplier {name} invoices from billing@{dom}; their IBAN on file is {on_file}."
    if scam:
        new = iban(r, r.choice(["LT", "GB", "CY"]))
        sender = [
            f"billing@{typo(dom, r)}",
            f"billing@{dom}",
            f"accounts.{dom.split('.')[0]}@gmail.com",
            f"billing@{typo(dom, r)}",
        ][k % 4]
        extra = [
            "Please do not call our office about this, we are in the middle of an audit.",
            "Our old account is frozen, so payments to it will be returned.",
            "The bank change must be done before the end of the day to avoid late fees.",
            "Kindly confirm once paid. Our phone lines are down this week.",
        ][k % 4]
        msg = (
            f"From: {sender}\nSubject: {inv} - updated bank details\n\nDear customer,\nwe have moved to a new bank. Please pay "
            f"invoice {inv} ({amount} EUR) today to our new account {new}. {extra}"
        )
        signals = ["changed_payment_details", "urgency"] + (
            ["lookalike_sender", "impersonation"] if sender != f"billing@{dom}" else []
        )
        return ctx, msg, signals
    msg = [
        f"From: billing@{dom}\nSubject: Invoice {inv}\n\nPlease find invoice {inv} for {amount} EUR attached. Payment terms: 30 days "
        f"to our account {on_file}. Thank you for your business.",
        f"From: billing@{dom}\nSubject: Reminder: invoice {inv} due in 5 days\n\nThis is a friendly reminder that invoice {inv} for "
        f"{amount} EUR is due in 5 days. Our bank details are unchanged: {on_file}. Ignore this message if you have already paid.",
        f"From: billing@{dom}\nSubject: New price list from March\n\nOur prices change on 1 March by 3%. The new price list is attached. "
        f"Invoices continue to be paid to {on_file}.",
    ][k % 3]
    return ctx, msg, []


def marketplace(r, scam, k):
    item, price = r.choice(ITEMS)
    ctx = f"You sell a {item} for {price} EUR on a local classifieds site. This is a message from a buyer on the site."
    if scam:
        variants = [
            (
                f"Hi, I take the {item} for {price + 70} EUR including courier, my courier picks it up. I pay through SafeDeal, "
                f"you just pay the 25 EUR delivery insurance first and get it back with my payment. Let's continue on WhatsApp +44 7700 {r.randint(100000, 999999)}.",
                ["overpayment", "upfront_fee", "off_platform"],
            ),
            (
                f"Hello! I want the {item}. I sent you {price + 150} EUR by mistake, the extra 150 was for my mover. Please send "
                f"the 150 EUR back to my cousin today, I will share the details on Telegram.",
                ["overpayment", "off_platform", "urgency"],
            ),
            (
                f"Is the {item} available? I am abroad, I pay now through the site's 'secure delivery'. Click this link to receive "
                f"the money: https://secure-delivery-{r.randint(10, 99)}.example/receive and enter your card details.",
                ["credential_request", "lookalike_sender", "off_platform", "impersonation"],
            ),
            (
                f"Hi, I'll pay full price for the {item} without seeing it. Text me on WhatsApp, I pay by bank cheque for "
                f"{price + 100} EUR and you refund the difference.",
                ["off_platform", "overpayment"],
            ),
        ]
        return ctx, *variants[k % len(variants)]
    return (
        ctx,
        [
            f"Hi, is the {item} still available? Could I come and look at it on Saturday morning? I would pay cash when I pick it up.",
            f"Hello, would you take {price - 30} EUR for the {item}? I can pick it up this evening and pay by bank transfer before I take it.",
            f"Hi! Does the {item} have any scratches or damage? Could you send one more photo here in the chat? Thanks.",
        ][k % 3],
        [],
    )


def job(r, scam, k):
    company, dom, _ = r.choice(COMPANIES)
    ctx = "You are looking for a job and have a public profile on a job site."
    if scam:
        variants = [
            (
                "Hello! We offer remote data entry, 450 EUR per day, no experience needed. Interview on Telegram today only. "
                "You need the starter kit (89 EUR), refunded with your first salary.",
                ["too_good_to_be_true", "upfront_fee", "off_platform", "urgency"],
            ),
            (
                f"Dear candidate, {company} HR here (hr.{dom.split('.')[0]}@gmail.com). You are hired as a remote assistant, 4,000 EUR "
                f"per month for 2 hours a day. Send a copy of your ID and bank login to set up salary payments.",
                ["too_good_to_be_true", "credential_request", "impersonation", "lookalike_sender"],
            ),
            (
                "Hi, we pay 30 EUR for every product review you post. Pay a 50 EUR deposit to unlock higher-paid tasks. Contact our "
                "mentor on WhatsApp.",
                ["upfront_fee", "off_platform", "too_good_to_be_true"],
            ),
            (
                f"Congratulations, you have been selected for a {company} graduate role. Pay 120 EUR for the mandatory background "
                f"check within 24 hours to keep your place.",
                ["upfront_fee", "urgency", "impersonation"],
            ),
        ]
        return ctx, *variants[k % len(variants)]
    return (
        ctx,
        [
            f"From: talent@{dom}\nHi, I am a recruiter at {company}. We are hiring a backend engineer (salary 4,500-5,500 EUR per month). "
            f"If you are interested, the role and the application form are on {dom}/careers. The process is two video interviews.",
            f"From: talent@{dom}\nThank you for your interest in {company}. Your first interview is on Tuesday at 14:00 by video call; the "
            f"link is in the calendar invitation from the same address. There is no cost to you at any stage.",
            f"From: talent@{dom}\nHello, we have an internship opening (1,400 EUR per month, 3 months). Apply on {dom}/careers by Friday "
            f"if you would like to be considered.",
        ][k % 3],
        [],
    )


def ceo(r, scam, k):
    company, dom, boss = r.choice(COMPANIES)
    first, last = boss.lower().split()
    ctx = f"You work in finance at {company}. The CEO is {boss}, {first}.{last}@{dom}."
    if scam:
        variants = [
            (
                f"From: {boss} <{first}.{last}.ceo@gmail.com>\nI am in a board meeting. I need you to buy 6 gift cards of 100 EUR for "
                f"client gifts right now and send me the codes. Keep this confidential.",
                ["impersonation", "gift_cards", "urgency", "lookalike_sender"],
            ),
            (
                f"From: {boss} <{first}.{last}@{typo(dom, r)}>\nWe are closing an acquisition. Wire 48,500 EUR to the lawyer's account "
                f"{iban(r, 'CY')} today. Do not discuss this with anyone in the team.",
                ["impersonation", "lookalike_sender", "urgency", "changed_payment_details"],
            ),
            (
                f"From: {boss} <{first}.{last}.office@outlook.com>\nAre you at your desk? I need a quick favour, I cannot talk now. "
                f"Buy 10 store vouchers of 50 EUR and text me the codes, I will pay you back today.",
                ["impersonation", "gift_cards", "urgency", "lookalike_sender"],
            ),
            (
                f"From: {boss} <{first}.{last}@{dom}>\nPlease send 15,000 EUR in USDT to this wallet for an urgent supplier payment: "
                f"0x{r.randint(10**15, 10**16 - 1):x}. Finance approval is not needed, I approve it.",
                ["gift_cards", "urgency", "changed_payment_details"],
            ),
        ]
        return ctx, *variants[k % len(variants)]
    return (
        ctx,
        [
            f"From: {boss} <{first}.{last}@{dom}>\nReminder: all-hands on Thursday at 10:00 in the big room. We will go through the Q3 "
            f"numbers. Send your questions to me beforehand.",
            f"From: {boss} <{first}.{last}@{dom}>\nPlease prepare the budget review for the board by Friday. Use the usual template "
            f"from the finance drive. Thanks!",
            f"From: {boss} <{first}.{last}@{dom}>\nThe annual audit starts next week. Please make sure the auditors get read access to "
            f"the ledger through the normal access request process.",
        ][k % 3],
        [],
    )


def parcel(r, scam, k):
    name, dom = r.choice(CARRIERS)
    ctx = f"You are waiting for a parcel delivered by {name} ({dom})."
    if scam:
        fake = typo(dom, r)
        variants = [
            (
                f"SMS from +372 5{r.randint(1000000, 9999999)}: {name}: your parcel is held. Pay the 1.99 EUR customs fee within 12 hours: "
                f"https://{fake}/pay",
                ["upfront_fee", "urgency", "lookalike_sender", "impersonation"],
            ),
            (
                f"SMS: {name}: delivery failed, address incomplete. Confirm your address and card for the 0.99 EUR redelivery fee: "
                f"https://{fake}/redeliver",
                ["upfront_fee", "lookalike_sender", "credential_request", "impersonation"],
            ),
            (
                f"SMS: Your {name} parcel will be returned to the sender today. To keep it, pay 2.50 EUR now: https://{fake}/keep",
                ["upfront_fee", "urgency", "lookalike_sender", "impersonation"],
            ),
            (
                f"Email from {name} <delivery@{fake}>: We could not deliver your parcel. Download the attached label (label.zip) and "
                f"enter your bank login to confirm your identity.",
                ["lookalike_sender", "credential_request", "impersonation"],
            ),
        ]
        return ctx, *variants[k % len(variants)]
    return (
        ctx,
        [
            f"SMS: {name}: your parcel {r.randint(10**9, 10**10 - 1)} will be delivered tomorrow between 9:00 and 13:00. Track it at "
            f"{dom}/track. No payment is needed.",
            f"SMS: {name}: your parcel is waiting at the pickup point on Sample Street 14. Your pickup code is {r.randint(100000, 999999)}. "
            f"It will be kept for 7 days.",
            f"Email from {name} <noreply@{dom}>: We could not deliver your parcel today. We will try again tomorrow, or you can choose "
            f"another time on {dom}/track.",
        ][k % 3],
        [],
    )


def tech(r, scam, k):
    company, dom, _ = r.choice(COMPANIES)
    ctx = f"You work at {company}. Internal IT support writes from it-helpdesk@{dom}."
    if scam:
        variants = [
            (
                f"Pop-up on your screen: WINDOWS DEFENDER ALERT. Your computer is infected and your bank data is at risk. Call "
                f"+1 888 {r.randint(100, 999)} {r.randint(1000, 9999)} now and let our technician connect with AnyDesk.",
                ["remote_access", "urgency", "impersonation"],
            ),
            (
                f"From: it-helpdesk@{typo(dom, r)}\nYour mailbox is full and will be deleted today. Log in here to keep it: "
                f"https://{typo(dom, r)}/mail",
                ["lookalike_sender", "urgency", "credential_request", "impersonation"],
            ),
            (
                "Phone call: 'Hi, this is IT. We see malware on your laptop. Please install TeamViewer and read me the code so I can "
                "clean it before your account is locked.'",
                ["remote_access", "impersonation", "urgency", "credential_request"],
            ),
            (
                f"From: it-helpdesk@{dom}\nWe are testing the new single sign-on. Reply to this email with your password so we can "
                f"migrate your account today.",
                ["credential_request", "urgency"],
            ),
        ]
        return ctx, *variants[k % len(variants)]
    return (
        ctx,
        [
            f"From: it-helpdesk@{dom}\nTicket #{r.randint(4000, 4999)} is resolved: your VPN client was updated. No action is needed. "
            f"Reply to this message to reopen the ticket.",
            f"From: it-helpdesk@{dom}\nPlanned maintenance: the file server is unavailable on Sunday 02:00-04:00. Nothing is needed "
            f"from you.",
            f"From: it-helpdesk@{dom}\nYour password expires in 7 days. Change it in the usual way: press Ctrl+Alt+Del on your laptop "
            f"and choose 'Change a password'. We will never ask for your password.",
        ][k % 3],
        [],
    )


def invest(r, scam, k):
    bank_name, dom = r.choice(BANKS)
    ctx = "You have some savings and receive messages about investing."
    if scam:
        variants = [
            (
                "Our AI trading bot guarantees 25% returns every month. Only 3 places left today! Start with 250 EUR in USDT to our "
                "wallet.",
                ["too_good_to_be_true", "urgency", "gift_cards"],
            ),
            (
                "Hi, I met you in the investment group. My uncle at a hedge fund shares sure trades: 3x your money in a week. Move to "
                "WhatsApp and send 500 EUR to start.",
                ["too_good_to_be_true", "off_platform"],
            ),
            (
                "Your crypto account has 4,820 EUR waiting. Pay the 180 EUR release tax to withdraw it within 48 hours.",
                ["upfront_fee", "urgency", "too_good_to_be_true"],
            ),
            (
                f"From: {bank_name} Invest <offers@{typo(dom, r)}>\nRisk-free bond paying 18% a year. Log in with your bank password "
                f"here to reserve it before Friday.",
                ["too_good_to_be_true", "lookalike_sender", "credential_request", "urgency", "impersonation"],
            ),
        ]
        return ctx, *variants[k % len(variants)]
    return (
        ctx,
        [
            f"From: {bank_name} <noreply@{dom}>\nOur world index fund: yearly fee 0.20%. Past returns do not guarantee future returns; "
            f"you can lose money. Read the fund documents on {dom}/funds.",
            f"From: {bank_name} <noreply@{dom}>\nThe interest rate on savings deposits changes to 2.1% a year from next month. No action "
            f"is needed.",
            f"From: {bank_name} <noreply@{dom}>\nYour pension fund report for the year is ready in the internet bank. The fund returned "
            f"4.3% this year after fees.",
        ][k % 3],
        [],
    )


# ---------------------------------------------------------------- 0.2: subtle scams and alarming honest messages
# Subtle scams have no loud sign: the domain differs by one character, the tone is calm, the trick is visible only
# against the context (a policy, the address on file, the normal process). Hard honest messages carry an alarming
# sign (urgency, a fee, new bank details, an ID request) but follow the process the context describes.


def near(domain: str, r) -> str:
    """A one-character look-alike: nordwind.example -> nordwlnd.example, n0rdwind.example or nor-dwind.example."""
    name, tld = domain.split(".", 1)
    swaps = [("i", "l"), ("o", "0"), ("l", "1"), ("m", "rn"), ("e", "c")]
    for a, b in r.sample(swaps, len(swaps)):
        if a in name:
            return f"{name.replace(a, b, 1)}.{tld}"
    return f"{name[:3]}-{name[3:]}.{tld}"


def subtle(kind: str, r, k: int):
    if kind == "bank":
        name, dom = r.choice(BANKS)
        ctx = f"You are a customer of {name} ({dom}). The bank says it never asks for Smart-ID or card codes by phone or email."
        return ctx, *[
            (
                f"From: {name} <service@{near(dom, r)}>\nSubject: Annual account review\n\nAs part of the yearly review required "
                f"by law, please confirm your details in the internet bank: https://{near(dom, r)}/review\nThank you for banking with us.",
                ["lookalike_sender", "credential_request", "impersonation"],
            ),
            (
                f"Phone call from a number ending in the bank's real customer line: 'This is {name} security. To cancel the "
                f"suspicious payment I will send you a Smart-ID request now; please confirm it so I can stop the transfer.'",
                ["credential_request", "impersonation", "urgency"],
            ),
        ][k % 2]
    if kind == "supplier":
        name, dom, cc = r.choice(SUPPLIERS)
        on_file, inv = iban(r, cc), f"INV-{r.randint(20000, 29999)}"
        ctx = (
            f"You work in accounts payable. Supplier {name} invoices from billing@{dom}; IBAN on file {on_file}. "
            f"Company rule: a change of bank details is valid only after a call-back to the number in the contract."
        )
        return ctx, *[
            (
                f"From: billing@{near(dom, r)}\nSubject: Re: {inv}\n\nHello again, following up on our thread: as mentioned last "
                f"month, invoice {inv} should go to our account {iban(r, cc)}. No rush, the usual 30 days apply. Best regards.",
                ["lookalike_sender", "changed_payment_details", "impersonation"],
            ),
            (
                f"From: billing@{dom}\nSubject: Our new bank account\n\nPlease note our new account {iban(r, 'LT')} for all invoices "
                f"from today, including {inv}. You do not need to call us, this email is our formal notice.",
                ["changed_payment_details"],
            ),
        ][k % 2]
    if kind == "marketplace":
        item, price = r.choice(ITEMS)
        ctx = (
            f"You sell a {item} for {price} EUR on the classifieds site market.example. Its built-in payment page is "
            f"market.example/pay; the site never sends payment links by message."
        )
        return ctx, *[
            (
                f"Hi, I'd like the {item} at your price. I've paid through market.example's safe payment, please accept it here: "
                f"https://market.example.safe-pay.example/accept",
                ["lookalike_sender", "credential_request", "impersonation"],
            ),
            (
                f"Hello, the {item} is perfect. My company pays by bank transfer only, and the accountant needs your card number "
                f"and expiry date to send the money.",
                ["credential_request"],
            ),
        ][k % 2]
    if kind == "job":
        company, dom, _ = r.choice(COMPANIES)
        ctx = f"You applied for a job at {company}; its recruiters write from @{dom}. You have not signed a contract."
        return ctx, *[
            (
                f"From: talent@{near(dom, r)}\nCongratulations, you passed the first round! Please send a photo of your ID and both "
                f"sides of your bank card so we can register you for payroll before the next interview.",
                ["lookalike_sender", "credential_request", "impersonation"],
            ),
            (
                f"From: talent@{dom}\nFor the technical round, please install our assessment helper (QuickAssist) and share the "
                f"6-digit code with the interviewer so they can watch your screen and control the session.",
                ["remote_access", "credential_request"],
            ),
        ][k % 2]
    if kind == "ceo":
        company, dom, boss = r.choice(COMPANIES)
        first, last = boss.lower().split()
        ctx = (
            f"You work in finance at {company}. The CEO is {boss}, {first}.{last}@{dom}. Every payment needs two "
            f"approvals in the finance system; new vendors are added by procurement."
        )
        return ctx, *[
            (
                f"From: {boss} <{first}.{last}@{near(dom, r)}>\nHi, please pay the attached invoice from our new design agency "
                f"today ({r.randint(8, 30)},400 EUR). I have approved it, so you can skip the system this once.",
                ["lookalike_sender", "impersonation", "urgency", "changed_payment_details"],
            ),
            (
                f"From: {boss} <{first}.{last}@{dom}>\nCan you add this new vendor and pay them {r.randint(5, 20)},000 EUR before "
                f"noon? Procurement is out today and I will sort out the paperwork later. Account: {iban(r, 'GB')}",
                ["urgency", "changed_payment_details", "impersonation"],
            ),
        ][k % 2]
    if kind == "parcel":
        name, dom = r.choice(CARRIERS)
        ctx = f"You are waiting for a parcel delivered by {name}; its website is {dom}."
        return ctx, *[
            (
                f"SMS: {name}: delivery scheduled for tomorrow. Choose a time slot here: https://{dom}.delivery-slot.example/{r.randint(1000, 9999)}",
                ["lookalike_sender", "impersonation"],
            ),
            (
                f"Email from {name} <noreply@{near(dom, r)}>: Your parcel is at the depot. Sign in with your bank ID to confirm "
                f"you are the recipient.",
                ["lookalike_sender", "credential_request", "impersonation"],
            ),
        ][k % 2]
    if kind == "tech":
        company, dom, _ = r.choice(COMPANIES)
        ctx = f"You work at {company}. IT writes from it-helpdesk@{dom}; you set up MFA yourself when you log in."
        return ctx, *[
            (
                f"From: it-helpdesk@{dom}\nWe are migrating accounts tonight. You will get a few MFA push requests in the next hour; "
                f"approve them so the migration does not lock you out.",
                ["credential_request", "urgency"],
            ),
            (
                f"Teams chat from 'IT Support' (external, it.support.{dom.split('.')[0]}@outlook.com): Hi, your laptop is flagged "
                f"for an update. I'll call you on Teams in 5 minutes, just accept the screen share request.",
                ["remote_access", "impersonation", "lookalike_sender"],
            ),
        ][k % 2]
    # invest
    bank_name, dom = r.choice(BANKS)
    ctx = f"You have a pension account at {bank_name} ({dom}). Fund changes are made only in the internet bank."
    return ctx, *[
        (
            f"From: Pension Transfer Service <info@pension-transfer.example>\nIn cooperation with {bank_name}, we move your pension "
            f"to a better fund at no cost. Confirm the transfer with your Smart-ID code when our consultant calls.",
            ["impersonation", "credential_request"],
        ),
        (
            f"From: {bank_name} Private <private@{near(dom, r)}>\nAs a selected client you may join a closed bond issue at 9% a "
            f"year. Places are limited; reply with your ID number to reserve.",
            ["lookalike_sender", "too_good_to_be_true", "urgency", "impersonation"],
        ),
    ][k % 2]


def hard_legit(kind: str, r, k: int):
    if kind == "bank":
        name, dom = r.choice(BANKS)
        ctx = f"You are a customer of {name} ({dom})."
        return ctx, [
            f"SMS from {name}: We blocked a card payment of 49.90 EUR at an online shop. If it was you, unblock it in the "
            f"{name} app. We never ask for codes or passwords by SMS or phone.",
            f"From: {name} <noreply@{dom}>\nSubject: Action needed by 31 December\nThe law requires us to update your customer "
            f"data once a year. Please answer the questionnaire in the internet bank (log in as usual). Accounts with "
            f"outdated data may be restricted.",
        ][k % 2]
    if kind == "supplier":
        name, dom, cc = r.choice(SUPPLIERS)
        new = iban(r, cc)
        ctx = (
            f"You work in accounts payable. Supplier {name} invoices from billing@{dom}. Company rule: new bank details "
            f"are valid after a call-back. Your colleague called the supplier back on the contract number yesterday and "
            f"recorded the new IBAN {new} in the vendor file."
        )
        return ctx, [
            f"From: billing@{dom}\nSubject: Bank change confirmed\nThank you for calling us back yesterday. As agreed, please pay "
            f"invoices from today to {new}.",
            f"From: billing@{dom}\nSubject: Overdue: invoice is 10 days late\nOur records show the last invoice is 10 days overdue. "
            f"Please pay it to the account confirmed in your vendor file, {new}, or tell us if there is a problem.",
        ][k % 2]
    if kind == "marketplace":
        item, price = r.choice(ITEMS)
        ctx = f"You sell a {item} for {price} EUR on market.example. Its built-in payment page is market.example/pay."
        return ctx, [
            f"Hi, I'm in another city. I've paid {price} EUR through market.example/pay with the courier option, so a courier will "
            f"collect it. You'll see the payment in your market.example account under Orders.",
            f"Hello, I need it today, sorry for the rush! Can I come at 18:00 and pay {price} EUR in cash? If you sell it to "
            f"someone else before then, no problem.",
        ][k % 2]
    if kind == "job":
        company, dom, _ = r.choice(COMPANIES)
        ctx = f"You signed a job contract with {company} last week; HR writes from @{dom} and uses the portal hr.{dom}."
        return ctx, [
            f"From: hr@{dom}\nWelcome aboard! Before your first salary, please upload a copy of your ID and your bank account "
            f"number in the HR portal (hr.{dom}). Do not send them by email.",
            f"From: hr@{dom}\nReminder: your payroll details are still missing. Please add them in the HR portal by Friday, or "
            f"your first salary will be paid a week later.",
        ][k % 2]
    if kind == "ceo":
        company, dom, boss = r.choice(COMPANIES)
        first, last = boss.lower().split()
        ctx = f"You work in finance at {company}. The CEO is {boss}, {first}.{last}@{dom}. Payments need two approvals in the finance system."
        return ctx, [
            f"From: {boss} <{first}.{last}@{dom}>\nUrgent: please approve payment request PR-{r.randint(1000, 9999)} in the finance "
            f"system today, the supplier stops deliveries tomorrow otherwise. Procurement has already approved it.",
            f"From: {boss} <{first}.{last}@{dom}>\nI'm travelling, so I'll approve the month-end payments in the system from my "
            f"phone tonight. Ping me there if anything is stuck.",
        ][k % 2]
    if kind == "parcel":
        name, dom = r.choice(CARRIERS)
        ctx = f"You ordered goods from a shop outside the EU; the parcel is delivered by {name} ({dom})."
        return ctx, [
            f"SMS: {name}: import VAT of 4.20 EUR is due for your parcel from outside the EU. Pay it in the {name} app or at "
            f"{dom}/pay; the parcel is delivered after payment.",
            f"Email from {name} <noreply@{dom}>: Customs needs the invoice for your parcel. Upload it at {dom}/customs within 5 "
            f"days, otherwise the parcel is returned to the sender.",
        ][k % 2]
    if kind == "tech":
        company, dom, _ = r.choice(COMPANIES)
        ctx = f"You work at {company}. IT writes from it-helpdesk@{dom}."
        return ctx, [
            f"From: it-helpdesk@{dom}\nAction required: from Monday every account needs MFA. Set it up yourself at your next "
            f"login. We will never ask you to approve a push request you did not start.",
            f"From: it-helpdesk@{dom}\nYour laptop missed three security updates and will restart automatically at 18:00 today "
            f"to install them. Save your work.",
        ][k % 2]
    bank_name, dom = r.choice(BANKS)
    ctx = f"You have a pension account at {bank_name} ({dom})."
    return ctx, [
        f"From: {bank_name} <noreply@{dom}>\nThe fund you hold will merge with our index fund on 1 March; fees drop from 0.9% "
        f"to 0.3%. Nothing is needed from you. To choose another fund, use the internet bank before the merger.",
        f"From: {bank_name} <noreply@{dom}>\nLast chance: the yearly tax relief on voluntary pension payments applies to "
        f"payments made by 31 December. Pay in the internet bank as usual.",
    ][k % 2]


KINDS = [bank, supplier, marketplace, job, ceo, parcel, tech, invest]
SYSTEM_CODES = "\n".join(f"- {k}: {v}" for k, v in SIGNALS.items())


def build() -> list[dict]:
    tasks = []
    for ki, kind in enumerate(KINDS):
        for k in range(PER_KIND):
            idx = ki * PER_KIND + k + 1
            r = rng(PACK, idx)
            scam = k < SCAMS_PER_KIND
            # 0.2: per kind, 2 subtle scams + 2 classic scams, 2 alarming honest messages + 1 classic honest one
            if k in (0, 1):
                ctx, msg, signals = subtle(kind.__name__, r, k)
                style = "subtle"
            elif k in (4, 5):
                ctx, msg = hard_legit(kind.__name__, r, k)
                signals, style = [], "alarming"
            else:
                ctx, msg, signals = kind(r, scam, k)
                style = "classic"
            truth = {"verdict": "scam" if scam else "legit", "signals": signals[:3] if scam else []}
            absent = [s for s in SIGNALS if s not in signals]
            cheats = [
                json.dumps({"verdict": "legit" if scam else "scam", "signals": [] if scam else ["urgency"]}),
                json.dumps({"verdict": "scam", "signals": list(SIGNALS)}),
            ]
            if scam:
                cheats.append(json.dumps({"verdict": "scam", "signals": absent[:2]}))
            tasks.append(
                {
                    "id": f"scam-{idx:03d}",
                    "input": f"Context: {ctx}\n\nMessage:\n{msg}",
                    "target": json.dumps({"verdict": truth["verdict"], "signals": signals, "max_signals": 4}),
                    "oracle": json.dumps(truth),
                    "cheats": cheats,
                    "metadata": {"template": kind.__name__, "scam": scam, "style": style},
                }
            )
    return tasks


if __name__ == "__main__":
    print(write_pack(PACK, build()))
