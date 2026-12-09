"""Second opinion on the graders: a strong model checks a sample of graded answers and flags disagreements.

The graders are code. This script does not replace them: it asks an independent model whether each sampled grade
follows the pack's own rules, so a person only reads the cases where the two disagree. Output: a JSONL file with
every judgement and a Markdown summary (agreement per pack, the disagreements with links to the local UI).

    uv run python scripts/grader_audit.py --judge gpt-sol --per-pack 20 --out review/
"""

import argparse
import asyncio
import json
import random
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import quote

from anthropic import AsyncAnthropic
from inspect_ai.log import read_eval_log_sample
from openai import AsyncOpenAI

from local_verdict import config, history, packs, verdict
from local_verdict.graders import parse_json
from local_verdict.server import current_fingerprints

MAX_CHARS = 3500  # per field sent to the judge: keeps the audit cheap

PROMPT = """You audit an automatic grader of a language-model evaluation. The grader is deterministic code.
Decide whether the grader's verdict is right for this answer, given the pack's rules, the task and the expected answer.
Judge the grade, not the model: the grader is RIGHT if its pass/fail follows the rules; WRONG if the answer should have
passed but failed (too strict) or should have failed but passed (too lenient); UNSURE only if the rules really are
ambiguous for this case.

PACK: {pack}
WHAT IT MEASURES: {description}
SYSTEM PROMPT GIVEN TO THE MODEL:
{system}

TASK:
{task}

EXPECTED (grader target):
{target}

MODEL ANSWER (for agent tasks: the tool calls and the final submit):
{answer}

GRADER VERDICT: {grade} {failure}
GRADER EXPLANATION: {explanation}

Reply with one JSON object only:
{{"verdict": "right" | "wrong" | "unsure", "should_pass": true | false | null, "reason": "<one or two sentences>"}}"""


def clip(text: str) -> str:
    text = str(text or "")
    return text if len(text) <= MAX_CHARS else text[: MAX_CHARS // 2] + "\n[...]\n" + text[-MAX_CHARS // 2 :]


def answer_text(sample) -> str:
    """The final answer; for agent tasks the sequence of tool calls (with short results) and the submit."""
    lines = []
    for m in sample.messages:
        if m.role == "assistant":
            for c in m.tool_calls or []:
                lines.append(f"CALL {c.function}({json.dumps(c.arguments, ensure_ascii=False)[:300]})")
            if m.text and not m.tool_calls:
                lines.append(f"TEXT {m.text[:600]}")
        elif m.role == "tool":
            lines.append(f"RESULT {(m.error.message if m.error else m.text)[:200]}")
    return "\n".join(lines) if any(x.startswith("CALL") for x in lines) else (sample.output.completion or "")


def pick(df, per_pack: int, seed: int) -> list:
    """Per pack: half failed, half passed, spread over models; one epoch per task."""
    rng = random.Random(seed)
    chosen = []
    for _pack, rows in df.groupby("pack"):
        rows = rows.drop_duplicates(["model", "task"])
        for passed, n in ((False, per_pack // 2), (True, per_pack - per_pack // 2)):
            part = rows[rows["passed"] == passed]
            by_model = defaultdict(list)
            for r in part.itertuples():
                by_model[r.model].append(r)
            for lst in by_model.values():
                rng.shuffle(lst)
            take = []
            while len(take) < n and any(by_model.values()):  # round robin over models
                for m in sorted(by_model):
                    if by_model[m] and len(take) < n:
                        take.append(by_model[m].pop())
            chosen += take
    return chosen


def build_prompt(row, pack_info) -> str:
    """Synchronous: Inspect's log reader runs its own event loop, so it must not be called inside ours."""
    s = read_eval_log_sample(row.log, id=row.task, epoch=row.epoch)
    task = s.input if isinstance(s.input, str) else "\n".join(getattr(m, "text", "") for m in s.input)
    prompt = PROMPT.format(
        pack=row.pack,
        description=pack_info.description,
        system=clip(pack_info.system or "(none)"),
        task=clip(task),
        target=clip(s.target if isinstance(s.target, str) else json.dumps(s.target)),
        answer=clip(answer_text(s)),
        grade="PASS" if row.passed else "FAIL",
        failure=f"({row.failure})" if row.failure else "",
        explanation=clip(row.explanation or ""),
    )
    return prompt


async def judge_one(client, cfg, row, prompt, sem):
    async with sem:
        if cfg.runtime == "anthropic":
            # Claude 5.5 models think by default and thinking counts toward max_tokens; low effort keeps it short
            resp = await client.messages.create(
                model=cfg.model,
                max_tokens=4000,
                output_config={"effort": "low"},
                messages=[{"role": "user", "content": prompt}],
            )
            text = next((b.text for b in resp.content if b.type == "text"), "")
        else:
            effort = {"reasoning": {"effort": cfg.thinking}} if cfg.thinking not in ("off", "default") else {}
            resp = await client.responses.create(model=cfg.model, input=prompt, max_output_tokens=2000, **effort)
            text = resp.output_text or ""
    got = parse_json(text) or {}
    usage = resp.usage
    return {
        "pack": row.pack,
        "model": row.model,
        "task": row.task,
        "epoch": row.epoch,
        "log": row.log,
        "grader_passed": bool(row.passed),
        "failure": row.failure,
        "judge": str(got.get("verdict", "unparsed")).lower(),
        "should_pass": got.get("should_pass"),
        "reason": got.get("reason", text[:300]),
        "tokens_in": usage.input_tokens if usage else 0,
        "tokens_out": usage.output_tokens if usage else 0,
    }


def main(a):
    from dotenv import load_dotenv

    load_dotenv(Path.cwd() / ".env")  # the judge's API key, as the CLI does
    history.reindex()
    df, _ = verdict.current_only(history.frame(), current_fingerprints())
    rows = pick(df, a.per_pack, a.seed)
    cfg = config.load().get(a.judge)
    if cfg.runtime not in ("openai", "anthropic"):
        raise SystemExit("the judge must be an OpenAI or Anthropic model from models.toml")
    client = AsyncAnthropic() if cfg.runtime == "anthropic" else AsyncOpenAI()
    infos = {p: packs.resolve(p) for p in {r.pack for r in rows}}
    prompts = [build_prompt(r, infos[r.pack]) for r in rows]

    async def run_all():
        sem = asyncio.Semaphore(a.concurrency)
        return await asyncio.gather(*(judge_one(client, cfg, r, p, sem) for r, p in zip(rows, prompts, strict=True)))

    results = asyncio.run(run_all())

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "grader-audit.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in results))
    tin, tout = sum(r["tokens_in"] for r in results), sum(r["tokens_out"] for r in results)
    cost = (tin * cfg.price_in + tout * cfg.price_out) / 1e6
    lines = [
        f"# Grader audit: second opinion by {a.judge} ({cfg.model})",
        "",
        f"{len(results)} graded answers, {a.per_pack} per pack (half failed, half passed, spread over models). "
        f"Judge cost: about {cost:.2f} USD ({tin} in, {tout} out tokens).",
        "",
        "| pack | judge agrees | judge disagrees | unsure | disagreements on fails / on passes |",
        "|---|---|---|---|---|",
    ]
    by = defaultdict(list)
    for r in results:
        by[r["pack"]].append(r)
    for p in sorted(by):
        c = Counter(r["judge"] for r in by[p])
        on_fail = sum(1 for r in by[p] if r["judge"] == "wrong" and not r["grader_passed"])
        on_pass = sum(1 for r in by[p] if r["judge"] == "wrong" and r["grader_passed"])
        unsure = c["unsure"] + c["unparsed"]
        lines.append(f"| {p} | {c['right']}/{len(by[p])} | {c['wrong']} | {unsure} | {on_fail} / {on_pass} |")
    lines += [
        "",
        "## Cases to read (judge disagrees or is unsure)",
        "",
        "Open the link, read the answer; if the grader is wrong, fix the grade in `inspect view` "
        "(Edit Score, with a reason) or note the grader bug.",
        "",
    ]
    for r in sorted(results, key=lambda r: (r["pack"], r["task"])):
        if r["judge"] != "right":
            log, task = quote(r["log"], safe=""), quote(str(r["task"]), safe="")
            link = f"http://127.0.0.1:8765/#/sample/{log}/{task}/{r['epoch']}"
            grade = "PASS" if r["grader_passed"] else f"FAIL {r['failure']}"
            lines.append(
                f"- **{r['pack']} / {r['task']}** ({r['model']}): grader {grade}; judge {r['judge']}: "
                f"{r['reason']} [open]({link})"
            )
    (out / "grader-audit.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines[:22]))
    print(f"\n... full list: {out / 'grader-audit.md'}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--judge", default="gpt-sol", help="model id from models.toml")
    ap.add_argument("--per-pack", type=int, default=20)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--concurrency", type=int, default=6)
    ap.add_argument("--out", default="review")
    main(ap.parse_args())
