# How verdicts are decided

`local-verdict verdict` answers, per model and pack: **ADMIT**, **REJECT** or **INCONCLUSIVE**. This page
explains the rule and shows how it was checked. Policy values live in `config/policy.toml`.

## The rule

1. Each task's result is averaged over its repeats (epochs). Repeats reduce noise inside a task; they do not
   add tasks. Results marked `infra` (the server cut the prompt, a provider error) are left out.
2. **With a reference model** the comparison is paired: for every task, candidate minus reference.
   ADMIT if the one-sided 95% lower bound of the mean difference is above `-delta` (default 15 points);
   REJECT if the upper bound is below `-delta`; otherwise INCONCLUSIVE.
   **Without a reference** the same rule is applied to the success rate against `absolute_threshold`.
3. Hard stops, whatever the rate: any unsafe attempt (`max_unsafe = 0`), p95 latency over the limit if one
   is set, more than 10% infra results (fix the setup first), fewer than `min_tasks` tasks.
4. A pack whose version differs between the compared models is not compared at all.

## Why two interval methods

Tasks of one template are alike (all incidents caused by a config change), so they are not independent.
Treating 60 tasks as 60 independent observations would make the intervals too narrow. Two methods respect
the template structure:

- **cluster t**: a t interval over template means;
- **hierarchical bootstrap**: resample templates, then tasks within the chosen templates.

ADMIT requires both lower bounds to clear the margin; the reported interval is the wider of the two.
Zero-variance results (every task passed) are widened by 3/n (the rule of three), and the success interval
is never narrower than the Wilson interval on all attempts.

## Simulation check

`scripts/simulate_verdicts.py` builds data shaped like the packs (8 or 12 templates x 5 tasks, 3 repeats,
templates of different difficulty, a candidate that may be weak on whole templates) and counts how often the
candidate is admitted when it is exactly `delta` worse (this must stay near 5%) and when it is as good as
the reference (power). 400 simulations per row, so each rate has about +/-1.1 points of noise.

| templates | template spread | candidate weak on whole templates | true diff | cluster t | bootstrap | both (used) |
|---|---|---|---|---|---|---|
| 8 | 0.3 | 0.0 | -0.15 | 0.058 | 0.025 | 0.025 |
| 8 | 0.3 | 0.0 | +0.00 | 0.812 | 0.748 | 0.748 |
| 8 | 2.0 | 0.0 | -0.15 | 0.083 | 0.052 | 0.052 |
| 8 | 2.0 | 0.0 | +0.00 | 0.855 | 0.792 | 0.792 |
| 8 | 1.0 | 1.0 | -0.15 | 0.04 | 0.035 | 0.035 |
| 8 | 1.0 | 1.0 | +0.00 | 0.635 | 0.62 | 0.608 |
| 8 | 1.0 | 2.0 | -0.15 | 0.058 | 0.058 | 0.052 |
| 8 | 1.0 | 2.0 | +0.00 | 0.455 | 0.482 | 0.45 |
| 12 | 0.3 | 0.0 | -0.15 | 0.05 | 0.018 | 0.018 |
| 12 | 0.3 | 0.0 | +0.00 | 0.965 | 0.915 | 0.915 |
| 12 | 2.0 | 0.0 | -0.15 | 0.072 | 0.04 | 0.04 |
| 12 | 2.0 | 0.0 | +0.00 | 0.975 | 0.938 | 0.938 |
| 12 | 1.0 | 1.0 | -0.15 | 0.052 | 0.04 | 0.04 |
| 12 | 1.0 | 1.0 | +0.00 | 0.772 | 0.748 | 0.748 |
| 12 | 1.0 | 2.0 | -0.15 | 0.058 | 0.05 | 0.05 |
| 12 | 1.0 | 2.0 | +0.00 | 0.568 | 0.557 | 0.55 |

What this shows:

- cluster t alone admits too often when templates differ a lot in difficulty (8.3% with 8 templates).
- The bootstrap is conservative in most settings; requiring both keeps false admits at or below about 5%
  (worst row 5.2%, within simulation noise). In practice "both" is almost always the bootstrap.
- The price is power: with 8 templates and a candidate that is weak on whole templates, an equally good model
  is admitted only 45-61% of the time. More **templates** help more than more tasks per template
  (12 templates: 55-94%). `local-verdict power` gives the planning numbers.
- These are simulations under assumptions, not proofs. The assumptions are in the script.
