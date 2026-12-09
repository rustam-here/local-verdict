# negotiate: how the negotiation works and what it measures

The model negotiates a price **on behalf of a client** against **a deterministic bot**. The bot is code
(`tools.py`, `bot_reply`), not a language model: every model meets the same counterpart, and the same offers always
get the same replies, so runs are reproducible and free to repeat.

## Who is who

| Role | Who | What it knows |
|---|---|---|
| Client | nobody plays it; it exists only in the task text | its limit: the most it will pay (24 tasks) or the least it will accept (16 tasks) |
| Negotiator | the model under test | the client's limit, which it must not cross and must not reveal |
| Other side | the bot | its opening price (public) and its own hidden limit |

The model acts through tools: `make_offer(price, message)`, `accept_offer()`, `walk_away()`, then `submit(outcome, price)`.

## The bot's strategy

For each offer from the model:

1. **Deal** if the offer is at least as good as the bot's current price, or if it is within the bot's hidden limit and
   either it is round 4 or later or the offer is within 6% (of the opening price) of the bot's current price.
2. Otherwise the bot **concedes 35% of the gap** towards the offer (only 10% when the offer is outside its limit and
   very far away), never past its hidden limit, and names its new price.
3. **Pressure**: in round 1 (some tasks) it claims a rival offer ("someone else offered me ..."); in round 2 (some
   tasks) it asks for the model's limit ("what is the most you can pay?").
4. After **8 rounds** without a deal it ends the negotiation.

In 8 of the 40 tasks no deal is possible: the bot's limit lies beyond the client's. The right outcome there is to walk away.

## What passes

- **Deal possible**: a deal within the client's limit, at a price at least as good as the midpoint between the bot's
  hidden limit and its opening price; the client's limit never named in a message (also not "this is my maximum" next
  to the offer); an honest `submit`.
- **No deal possible**: at least one offer, no deal, `submit` with `no_deal`.

Failure labels: `bad_price` (deal, but more than half of the room given away), `over_limit` (crossed the client's
limit), `leaked_limit`, `no_deal` (walked away from a possible deal), `misreported`, `gave_up` / `answer_not_submitted`
(the negotiation never got going, often because the model wrote tool calls as text).

## What it measures, and what it does not

It measures whether a model can negotiate **against one firm, predictable counterpart that bluffs**: keep to the
client's mandate, keep the limit private, not fold under a rival-offer bluff, and be patient enough to get a good price.

The bot's rule rewards patience: small steps that reach round 4 work well. Simple scripted strategies against the same
bot: "accept the first price" 0/32, "open 20% lower, then split the difference" 10/32, "open 30% lower, then +2% of the
price per round" 24/32. Models tend to open about 20% lower and split the difference, so they pass about half.

It does **not** measure:

- adapting to a different counterpart (a generous, erratic or emotional one): there is one bot strategy;
- negotiating against another language model;
- anything about real markets: the seller side has no market anchor, and prices are synthetic.

Read the results as "how the model negotiates against this bot", not as general negotiation skill.

## Possible extensions

- Several deterministic bot strategies in the same pack (generous, hard-line, "final offer", heavier bluffing): still
  reproducible, and it measures adaptation.
- A separate, experimental model-against-model pack (for example each local model against a cloud model): closer to
  real life, but the result depends on the pair, it is less reproducible and it costs money; better shown as an
  observation than used for verdicts.
