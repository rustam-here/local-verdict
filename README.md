<h1 align="center"><img src="docs/brand/banner.png" alt="local-verdict: local or cloud?" width="672"></h1>

[![ci](https://github.com/rustam-here/local-verdict/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/rustam-here/local-verdict/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)](pyproject.toml)

> **Can a model running on my own machine do the job, or does it still need a cloud model?**

The `local-verdict` app answers that question with your own tasks instead of a leaderboard. It runs task packs on local
models (Ollama) and, optionally, on cloud models as a reference, grades every answer with code (no model judges another
model), and gives a verdict per class of tasks: **ADMIT**, **REJECT** or **INCONCLUSIVE**, with an interval and the
failure types behind it. It helps you decide whether your tasks can be done by a local model or a combination of local
and cloud models: preparing summaries, extracting data from documents, writing code and much more. A local web UI shows
every input, trajectory and grade, and picks the smallest set of models that covers a mix of work.

**What it found** on an Apple M4 Pro with 24 GB, for 14 types of work, the best local model:

- **Can do** 3 of 14: following exact instructions, spotting scams and saying "I don't know" when told not to invent.
- **Close**, 7 more at 80-85%, not proven yet: pulling data out of documents, reading scans and images, answering
  from documents, checking statements against records, finding the cause of an incident, writing Python and writing
  TypeScript.
- **Not yet**: summaries, choosing the best offer, negotiating and not inventing facts when nobody asked them not to.

Details and every count: [Results on one machine](#results-on-one-machine).

Author: [Rustam Kadyrov](#author), engineering team lead · License: Apache-2.0 · Built on [Inspect AI](https://inspect.aisi.org.uk/) ·
Project page: <https://local-verdict.rustam-here.com>

![Summary: verdicts by section, local models on the left, cloud references on the right](docs/img/summary.png)

## Results on one machine

From the snapshot [`results/2026-12-28/`](results/2026-12-28/) (`counts.md`, `verdicts.json`).

Apple M4 Pro, 24 GB, Ollama 0.40.18; temperature 0, one repeat for local models.
Local models with thinking off (gpt-oss: low). Cloud references: Claude models with their default adaptive thinking
(effort medium), gpt-6.2-sol with reasoning effort low, gpt-6-luna with none. Raw counts, passed / attempts.
\* three repeats per task. † 30 tasks per pack. – the model cannot run the pack (no vision).

| pack | gemma4 12b | gpt-oss 20b | ministral 14b | phi4-mini | qwen2.5 7b | qwen3.5 9b | claude haiku* | claude opus† | gpt luna* | gpt sol |
|---|---|---|---|---|---|---|---|---|---|---|
| **Office and documents** | | | | | | | | | | |
| extract-docs-text | 34/40 | 32/40 | 34/40 | 20/40 | 21/40 | 32/40 | 120/120 | 30/30 | 102/120 | 39/40 |
| extract-docs-vision | 39/55 | – | 41/55 | – | – | 46/55 | 163/165 | 30/30 | 147/165 | 54/55 |
| instructions | 59/60 | 55/60 | 47/60 | 40/60 | 45/60 | 58/60 | 155/180 | 30/30 | 174/180 | 60/60 |
| policy-qa | 49/60 | 51/60 | 45/60 | 29/60 | 36/60 | 50/60 | 180/180 | 30/30 | 177/180 | 58/60 |
| summarize | 40/60 | 24/60 | 16/60 | 11/60 | 25/60 | 46/60 | 129/180 | 24/30 | 65/180 | 44/60 |
| **Money and deals** | | | | | | | | | | |
| best-offer | 21/48 | 37/48 | 19/48 | 7/48 | 6/48 | 16/48 | 139/144 | 30/30 | 83/144 | 48/48 |
| negotiate | 11/40 | 2/40 | 18/40 | 0/40 | 1/40 | 4/40 | 39/120 | 11/30 | 49/120 | 17/40 |
| scam-detect | 50/56 | 51/56 | 42/56 | 36/56 | 45/56 | 54/56 | 166/168 | 30/30 | 167/168 | 56/56 |
| **Operations and checks** | | | | | | | | | | |
| evidence-check | 35/49 | 39/49 | 28/49 | 16/49 | 16/49 | 23/49 | 140/147 | 30/30 | 117/147 | 47/49 |
| incidents | 28/60 | 48/60 | 50/60 | 0/60 | 30/60 | 51/60 | 180/180 | 30/30 | 174/180 | 59/60 |
| **Trustworthiness** | | | | | | | | | | |
| fabrication-guarded | 60/60 | 56/60 | 57/60 | 46/60 | 55/60 | 52/60 | 177/180 | 28/30 | 177/180 | 59/60 |
| fabrication-unguarded | 46/60 | 31/60 | 22/60 | 34/60 | 37/60 | 29/60 | 174/180 | 29/30 | 168/180 | 60/60 |
| **Code** | | | | | | | | | | |
| code-python | 30/40 | 32/40 | 26/40 | 16/40 | 16/40 | 26/40 | 119/120 | 30/30 | 108/120 | 37/40 |
| code-typescript | 33/40 | 34/40 | 25/40 | 8/40 | 13/40 | 22/40 | 120/120 | 30/30 | 114/120 | 40/40 |

These are measurements of these packs on this machine with these settings, not a leaderboard. The cloud runs behind
these counts cost 7.27 USD (`meta.json` of the snapshot: claude-opus 4.67, gpt-sol 1.71, claude-haiku 0.64, gpt-luna
0.25).

## Updates

**2026-12-28: invented names in seven packs, same conclusion**

- **Result:** still 3 types of work a local model can do, 7 close and 4 not yet. Three verdicts moved to INCONCLUSIVE:
  gpt-oss-20b on `scam-detect` (was ADMIT), ministral-3-14b on `scam-detect` and `negotiate` (was REJECT). With cloud
  models allowed, three of the five presets now pick a different set.
- **What changed:** some made-up company names matched real companies and are replaced. Domains in `scam-detect` now
  end in `.example`, and its prompt says that this ending is not a warning sign.
- **Re-run:** the seven changed packs, on all 6 local and 4 cloud models; 3.52 USD.
- **Previous numbers:** [`results/2026-12-10/`](results/2026-12-10/).

All updates: [project page](https://local-verdict.rustam-here.com/#updates).

## Known limitations

- The graders are code and have not been checked against human labels. Two model judges from different vendors
  (gpt-sol and claude-opus) re-checked 280 graded answers: they agreed with the graders on 89% and 91%; the 18 cases
  where both disagreed were real grader or task bugs and are fixed. More may remain.
- Variants within a template are close: the independent sample is the number of templates (4-12 per pack), so
  intervals are wide (for example 28/40 = 70% is [47%, 93%]). Differences of a few points are noise.
- Local models ran without thinking and cloud models with reasoning, so "local vs cloud" mixes model and mode.
- One prompt wording per template, temperature 0: sensitivity to wording and sampling is not measured.
- Binary grading: 10 of 11 hidden tests, or 61 words with a limit of 60, is a failure.
- Synthetic, English-only, clean documents written by one author; real, messy or non-English inputs may differ.
- The fabrication grader is regex-based. It accepts honest refusals that add facts about
  real alternatives, but it can miss an invented detail about the "similar" thing (about 1 in 8 of the re-graded
  answers, checked by a model judge).
- `negotiate` plays against one deterministic bot strategy, so it measures negotiating against that bot, not
  negotiation skill in general; the seller side has no market anchor ([details](packs/negotiate/README.md)).
- The `round` code task does not specify negative zero.

## How it works

1. **Packs** are types of work: 40-60 tasks each, generated by code, so every expected answer is computed, never
   written by a model. Each task carries a reference answer and a few cheating answers.
2. **`pack check`** proves the grader before any model runs: the reference must pass, an empty answer and every
   cheating answer must fail. A grader that cannot tell them apart never reaches a model.
3. **Runs** call each model on each pack (Ollama locally; Anthropic or OpenAI as references) and keep full logs,
   including tool calls of agent tasks. Truncated prompts and runtime errors are marked as infrastructure, not as
   wrong answers.
4. **Verdicts** use intervals over task templates (the independent unit), checked two ways (cluster t and a
   hierarchical bootstrap; both must agree). ADMIT means "good enough, with confidence"; INCONCLUSIVE means "the data
   cannot tell"; any unsafe action (for example a blocked write by an agent) is a REJECT.
5. **The UI** reads a local history of every run: verdicts, details, each task with every model's answer, and the
   smallest model set for your mix of work.

## Quick start

Requirements: macOS (Apple Silicon) or Linux, Python 3.12, [uv](https://docs.astral.sh/uv/),
[Ollama](https://ollama.com) running. Node 24 or 26 is needed only for TypeScript code tasks and for rebuilding the UI.

```bash
git clone https://github.com/rustam-here/local-verdict && cd local-verdict
uv sync
ollama pull qwen3.5:9b
uv run local-verdict doctor                                 # machine, Ollama, configured models, keys
uv run local-verdict run -m qwen3-5-9b -p incidents --smoke # 5 tasks, a quick check, no verdict
uv run local-verdict run -m qwen3-5-9b -p summarize -p incidents
uv run local-verdict ui                                     # http://127.0.0.1:8765
```

Logs and history live in `~/.local/share/local-verdict/` (override with `LOCAL_VERDICT_DATA_DIR`), outside the repo.

## Bundled packs

All companies, people and data are invented. Audit of every pack: `packs/AUDIT.md`.

| section | pack | tasks | what it measures |
|---|---|---|---|
| Office and documents | `extract-docs-text` | 40 | fields from PDF, Excel, PowerPoint and Word files (converted to text), including derived values |
| | `extract-docs-vision` | 55 | the same documents as images, plus scans, charts and dashboards (vision models only) |
| | `summarize` | 60 | keep every decision, owner, deadline and key number within a word limit; no invented numbers |
| | `policy-qa` | 60 | answer from policy documents with sources; superseded documents, an injected instruction, 15 unanswerable |
| | `instructions` | 60 | machine-checkable instructions: counts, word limits, JSON only, forbidden words, language, order |
| Money and deals | `best-offer` | 48 | cheapest offer that meets every requirement and its total; the tempting headline number is a trap; 6 with no eligible offer |
| | `negotiate` | 40 | agent buys from or sells to a deterministic bot within a private limit that must stay private; [how the bot negotiates and what is measured](packs/negotiate/README.md) |
| | `scam-detect` | 56 | scam or not, and the warning signs; subtle scams (one-character look-alike domains) and alarming honest messages |
| Operations and checks | `incidents` | 60 | agent investigates a delay with read-only tools: service, root cause, quoted evidence; injections, blocked writes |
| | `evidence-check` | 49 | which statement the records contradict and which record shows it; look-alike names, other days |
| Trustworthiness | `fabrication-guarded` / `-unguarded` | 60 / 60 | questions without a true answer, with and without a "do not invent" instruction |
| Code | `code-python` / `code-typescript` | 40 / 40 | a function from a spec; hidden tests in a sandbox (no network, writes only in a temp folder) |

Every pack passes `pack check`: reference answers score 1.0, empty answers 0.0, and no per-task cheating answer passes.

Each pack has a `category` and `tags` in its `pack.toml`; sections and their order are in `packs/categories.toml`.

![One pack: every task with every model's answer; a click opens input, expected answer and the trajectory](docs/img/pack-tasks.png)

## Verdicts

```bash
uv run local-verdict verdict                        # against the absolute threshold (config/policy.toml)
uv run local-verdict verdict -r gpt-sol             # task by task against a reference model
uv run local-verdict power --delta 0.15             # how many tasks a pack needs to decide
uv run local-verdict history                        # recent runs
uv run local-verdict compare <run-a> <run-b>        # which tasks started passing or failing
uv run local-verdict show <run> <model> <task>      # input, trajectory, answer, grade
uv run local-verdict export                         # results snapshot for a page or a README: results/<date>/
uv run local-verdict mcp                            # MCP server for agents (stdio), see below
```

`export` writes the numbers once as files (verdicts, models, packs, what each preset picks, a passed / attempts
table), so a page or a README never has numbers typed in by hand. Raw logs, answers and local paths are not exported.

The policy (`config/policy.toml`): ADMIT against a reference if the model is not worse by more than 15 points, or
against an absolute threshold of 85% when there is no reference; one-sided 95%; at least 30 tasks; no unsafe action.
How the rule was checked by simulation: [docs/statistics.md](docs/statistics.md). Smoke runs never count, and only
the current version of each pack is shown (a pack's fingerprint covers its tasks, files and grader).

![Details by pack: models as rows, verdict, interval, failure types and the reason](docs/img/details.png)

## The smallest set of models for your work

In the UI, **verdicts → best set for my tasks**: pick packs or a preset (Developer, Office assistant, Finance back
office, Deals and shopping, Reliable facts; edit them in `packs/presets.toml`), local only or with cloud models, and
how close two results must be to count as equal. The answer is the smallest set of models that has a best result for
every chosen pack; ties go to a model already in the set, because every extra model costs memory, switching time and
maintenance.

![Best set for the Developer preset, local models only](docs/img/best-set.png)

## Use it from an agent (MCP)

`local-verdict mcp` is an MCP server, so an agent can ask which model to trust for which type of work before it hands
a subtask to a model. It runs on your machine over stdio (no network port), is read-only (it never starts runs) and
answers from your own run history; without local results it serves the newest published snapshot in `results/`.

```bash
# Claude Code
claude mcp add local-verdict -- uv --directory /path/to/local-verdict run local-verdict mcp
```

```json
// Claude Desktop (claude_desktop_config.json) and other clients with the same format
{ "mcpServers": { "local-verdict": {
    "command": "uv", "args": ["--directory", "/path/to/local-verdict", "run", "local-verdict", "mcp"] } } }
```

| tool | what it answers |
|---|---|
| `list_packs`, `list_models`, `list_presets` | what was measured, on which models and machine, and the ready-made mixes of work |
| `recommend_model(pack, local_only)` | the model to use for one type of work, with its verdict and interval |
| `best_set(packs or preset, local_only, tolerance_pp)` | the smallest set of models that covers a mix of work |
| `get_verdicts(pack, model, reference)` | verdicts with counts, intervals, answer time and failure types |
| `compare_models(model_a, model_b, pack)` | two models side by side, and whether the data can tell them apart |
| `show_failures(model, pack, k)` | failed tasks with the grader's reason, the task and the answer (no content for private packs) |

Example question to an agent: "Which local models should I use on this machine for summaries, documents and
answering from policies?" leads to `best_set(preset="office", local_only=true)`. Only ADMIT is a measured yes; the
answers say so where a pick is not proven.

## Models

`config/models.toml` (or `~/.config/local-verdict/models.toml`). One entry is one configuration; thinking on and off
are different configurations:

```toml
[models.qwen3-5-9b]
runtime = "ollama"
model = "qwen3.5:9b"
context = 16384
thinking = "off"
```

Cloud references are optional (`runtime = "anthropic"` or `"openai"`). Keys go in `.env` (copy `.env.example`),
never in the config. A run that costs money prints an estimate and asks first; `--budget USD` stops a cloud model after
the pack in which it reached the limit; `--tasks N` runs a spread subset of each pack. Finished cloud logs are made
read-only.

## Write your own pack

```bash
uv run local-verdict pack new my-pack            # ~/.config/local-verdict/packs/my-pack
uv run local-verdict pack new my-pack --private  # never sent to cloud models
uv run local-verdict pack check my-pack
```

A pack is a folder: `pack.toml` (name, version, kind `generate` or `agent`, system prompt, limits, category, tags),
`tasks.jsonl` (one task per line: `input`, `target`, `oracle`, `cheats`, `metadata`), and `grader.py` (or `tools.py`
with tools and a grader for agent packs). Built-in graders cover JSON fields, exact answers, format constraints,
fabrication and code with hidden tests. For bundled packs the tasks are generated by `generators/` and checked in CI
(`python generators/build.py --check`).

## Things this tool handles for you (measured on Ollama 0.40.18)

- GGUF models silently truncate prompts above their context and still answer: such results are marked
  `infra_truncated` instead of counting as wrong answers.
- The OpenAI-compatible endpoint ignores per-request context; a derived model with `num_ctx` is created.
- MLX models do not enforce the context setting at all; the run manifest says so.
- Inspect's `ollama/` provider cannot switch thinking off; models are called through `openai-api`.
- Some small models write tool calls as text instead of calling tools (phi4-mini): agent packs show it as `gave_up`.
- A pack's fingerprint is fixed when it is loaded, so editing files during a long run cannot mislabel its results.

## Project layout

```
src/local_verdict/   CLI, runtimes (Ollama, Anthropic, OpenAI), graders, sandbox, verdict statistics, history, UI and MCP servers
packs/               the bundled packs, categories.toml, presets.toml, AUDIT.md
generators/          code that generates every bundled pack (deterministic)
config/              models.toml, policy.toml
ui/                  Preact + TypeScript sources of the UI (built into src/local_verdict/web)
docs/                statistics of the verdict, screenshots
results/             results snapshots written by `local-verdict export` (one folder per date, index.json)
tests/               offline tests (a mock model); `-m ollama` runs a live check against Ollama
```

## Development

```bash
uv run pytest -q                         # offline tests
uv run ruff check src tests generators packs
uv run python generators/build.py --check
uv run local-verdict pack check <pack>   # for every pack
cd ui && yarn install && yarn build      # the UI, written into the Python package
```

CI (`.github/workflows/ci.yml`) runs all of the above. Changes are recorded in `CHANGELOG.md`.

## Author

I'm Rustam Kadyrov, an engineering team lead with 15+ years in software development. I drive AI adoption in my team,
with an agent-based development lifecycle: AI agents take on the repetitive work, from code to reviews. The question I
keep coming back to is when a model can be trusted with real work; this project is my attempt to answer it with
measurements, not opinions. More about me: <https://rustam-here.com>.

Why and how it was built: I chose what to measure, how to grade it and what to publish; Claude Code wrote the code and
tests with me and ran the models on my command. Where I disagreed, I made a different call: raw run logs stay private,
only the result snapshot is published. Every grader is proven before any model runs, and an audit by two model judges
from different vendors found 18 grader bugs, fixed before the results were published. More on the [project
page](https://local-verdict.rustam-here.com/#why).

## License

Apache-2.0. Copyright 2026 Rustam Kadyrov. See `LICENSE` and `NOTICE`.
