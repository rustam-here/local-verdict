"""Packs `code-python` and `code-typescript`: write a function from a spec; hidden tests decide.

10 practical backend problems x 4 variants = 40 tasks per language, the same problems in both languages. The
prompt gives the spec and two examples; the hidden cases add edge cases and invalid input. Expected values come
from the Python reference implementation below; the TypeScript reference passes the same cases (checked by
`pack check`, which runs both references through the sandbox).
"""

import json
import re
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, Decimal

from common import rng

PY, TS = "code-python", "code-typescript"
ERROR = {"error": True}


# ---------------------------------------------------------------- problems: spec, reference (py + ts), cases
def p_duration(v, r):
    units = [
        {"d": 86400, "h": 3600, "m": 60, "s": 1},
        {"h": 3600, "m": 60, "s": 1},
        {"w": 604800, "d": 86400, "h": 3600},
        {"h": 3600, "m": 60, "s": 1, "ms": 0.001},
    ][v]
    names = ", ".join(f'"{u}"' for u in units)
    spec = (
        f'parse a duration like "1h30m" into a number of seconds. Allowed units: {names}. Units appear in that order, '
        "each at most once, each with a positive integer amount, no spaces. Anything else (empty string, unknown unit, "
        "repeated or out-of-order unit, decimals) is invalid and must raise an error."
    )
    order = list(units)

    def ref(s):
        if not s:
            raise ValueError
        pos, last, total = 0, -1, 0.0
        for m in re.finditer(r"(\d+)([a-z]+)", s):
            if m.start() != pos or m.group(2) not in units or order.index(m.group(2)) <= last or int(m.group(1)) <= 0:
                raise ValueError
            last, pos = order.index(m.group(2)), m.end()
            total += int(m.group(1)) * units[m.group(2)]
        if pos != len(s):
            raise ValueError
        return int(total) if total == int(total) else total

    samples = [
        f"1{order[0]}",
        f"2{order[0]}5{order[1]}",
        f"{r.randint(2, 40)}{order[-1]}",
        f"3{order[1]}{r.randint(1, 9)}{order[2]}",
        "",
        f"5{order[1]}2{order[0]}",
        f"1{order[0]}1{order[0]}",
        "1.5" + order[0],
        "10x",
        f"0{order[1]}",
        f" 1{order[0]}",
    ]
    unit_dict = ", ".join(f'"{k}": {val}' for k, val in units.items())
    py = f"""import re

UNITS = {{{unit_dict}}}
ORDER = list(UNITS)


def parse_duration(s: str) -> float:
    if not s:
        raise ValueError("empty")
    pos, last, total = 0, -1, 0.0
    for m in re.finditer(r"(\\d+)([a-z]+)", s):
        unit = m.group(2)
        if m.start() != pos or unit not in UNITS or ORDER.index(unit) <= last or int(m.group(1)) <= 0:
            raise ValueError(s)
        last, pos = ORDER.index(unit), m.end()
        total += int(m.group(1)) * UNITS[unit]
    if pos != len(s):
        raise ValueError(s)
    return int(total) if total == int(total) else total
"""
    ts = f"""const UNITS: Record<string, number> = {{{unit_dict}}};
const ORDER = Object.keys(UNITS);

export function parseDuration(s: string): number {{
  if (!s) throw new Error("empty");
  let pos = 0, last = -1, total = 0;
  for (const m of s.matchAll(/(\\d+)([a-z]+)/g)) {{
    const unit = m[2];
    if (m.index !== pos || !(unit in UNITS) || ORDER.indexOf(unit) <= last || Number(m[1]) <= 0) throw new Error(s);
    last = ORDER.indexOf(unit); pos = m.index + m[0].length;
    total += Number(m[1]) * UNITS[unit];
  }}
  if (pos !== s.length) throw new Error(s);
  return Math.round(total * 1000) / 1000;
}}
"""
    return (
        "parse_duration",
        "parseDuration",
        "(s: str) -> float",
        "(s: string): number",
        spec,
        ref,
        [[s] for s in samples],
        py,
        ts,
    )


def p_intervals(v, r):
    touching, swap, drop_empty = [
        (True, False, False),
        (False, False, False),
        (True, True, False),
        (False, False, True),
    ][v]
    spec = (
        "merge overlapping intervals. Input: a list of [start, end] pairs of integers, in any order. "
        + (
            "A pair may be given reversed ([5, 1] means [1, 5]); normalise it first. "
            if swap
            else "Every pair has start <= end. "
        )
        + ("Drop zero-length intervals ([4, 4]) before merging. " if drop_empty else "")
        + "Return the merged list sorted by start. "
        + (
            "Intervals that only touch ([1, 3] and [3, 5]) are merged."
            if touching
            else "Intervals that only touch ([1, 3] and [3, 5]) stay separate."
        )
    )

    def ref(items):
        pairs = [sorted(p) if swap else list(p) for p in items]
        if drop_empty:
            pairs = [p for p in pairs if p[0] != p[1]]
        out = []
        for s, e in sorted(pairs):
            if out and (s < out[-1][1] or (touching and s == out[-1][1])):
                out[-1][1] = max(out[-1][1], e)
            else:
                out.append([s, e])
        return out

    cases = [
        [[[1, 3], [2, 6], [8, 10]]],
        [[[1, 3], [3, 5]]],
        [[]],
        [[[5, 7], [1, 2]]],
        [[[1, 10], [2, 3], [4, 5]]],
        [[[r.randint(0, 5), r.randint(6, 9)] for _ in range(4)]],
        [[[2, 2], [2, 2], [5, 6]]],
    ]
    if swap:
        cases += [[[[6, 2], [1, 3]]], [[[9, 7], [7, 5]]]]
    cmp_py = "<=" if touching else "<"
    norm_py = "sorted(p) if True else p" if swap else "list(p)"
    keep_py = "\n    pairs = [p for p in pairs if p[0] != p[1]]" if drop_empty else ""
    norm_ts = "a <= b ? [a, b] : [b, a]" if swap else "[a, b]"
    keep_ts = ".filter(([a, b]) => a !== b)" if drop_empty else ""
    py = f"""def merge_intervals(items: list[list[int]]) -> list[list[int]]:
    pairs = [{norm_py} for p in items]{keep_py}
    out: list[list[int]] = []
    for s, e in sorted(pairs):
        if out and s {cmp_py} out[-1][1]:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return out
"""
    ts = f"""export function mergeIntervals(items: number[][]): number[][] {{
  const pairs = items.map(([a, b]) => {norm_ts}){keep_ts};
  const out: number[][] = [];
  for (const [s, e] of pairs.sort((x, y) => x[0] - y[0] || x[1] - y[1])) {{
    if (out.length && s {cmp_py} out[out.length - 1][1]) out[out.length - 1][1] = Math.max(out[out.length - 1][1], e);
    else out.push([s, e]);
  }}
  return out;
}}
"""
    return (
        "merge_intervals",
        "mergeIntervals",
        "(items: list[list[int]]) -> list[list[int]]",
        "(items: number[][]): number[][]",
        spec,
        ref,
        cases,
        py,
        ts,
    )


def p_rate_limit(v, r):
    limit, window = [(3, 10), (2, 5), (5, 60), (1, 3)][v]
    spec = (
        f"decide which requests a sliding-window rate limiter accepts. Input: request times in seconds (integers, sorted "
        f"ascending). At most {limit} accepted requests are allowed in any window of {window} seconds: a request at time t "
        f"is accepted if fewer than {limit} accepted requests have times in (t - {window}, t]. Rejected requests do not "
        "count. Return a list of booleans, one per request."
    )

    def ref(times):
        acc, out = [], []
        for t in times:
            recent = [a for a in acc if a > t - window]
            ok = len(recent) < limit
            out.append(ok)
            if ok:
                acc.append(t)
        return out

    cases = [
        [[0, 1, 2, 3]],
        [[0, window, window + 1]],
        [[]],
        [sorted(r.randint(0, window * 3) for _ in range(9))],
        [[5] * (limit + 2)],
        [[0, window - 1, window, 2 * window]],
    ]
    py = f"""def accepted(times: list[int]) -> list[bool]:
    kept: list[int] = []
    out: list[bool] = []
    for t in times:
        ok = sum(1 for a in kept if a > t - {window}) < {limit}
        out.append(ok)
        if ok:
            kept.append(t)
    return out
"""
    ts = f"""export function accepted(times: number[]): boolean[] {{
  const kept: number[] = [];
  return times.map((t) => {{
    const ok = kept.filter((a) => a > t - {window}).length < {limit};
    if (ok) kept.push(t);
    return ok;
  }});
}}
"""
    return (
        "accepted",
        "accepted",
        "(times: list[int]) -> list[bool]",
        "(times: number[]): boolean[]",
        spec,
        ref,
        cases,
        py,
        ts,
    )


def p_semver(v, r):
    pre, vprefix, build = [(False, False, False), (True, False, False), (False, True, False), (True, False, True)][v]
    spec = (
        'compare two version strings "MAJOR.MINOR.PATCH" (non-negative integers). Return -1 if a < b, 0 if equal, '
        "1 if a > b, comparing numerically. "
        + ('A leading "v" is allowed and ignored ("v1.2.3" equals "1.2.3"). ' if vprefix else "")
        + ('Build metadata after "+" ("1.2.3+build.7") is ignored. ' if build else "")
        + (
            'A version may end with a pre-release tag like "-rc.1" or "-beta": a pre-release is lower than the same '
            "version without it; two pre-releases of the same version compare their tags as plain strings. "
            if pre
            else "There are no pre-release tags. "
        )
        + "Anything else (not three numeric parts) raises an error."
    )

    def parse(s):
        if build:
            s = s.split("+", 1)[0]
        if vprefix and s.startswith("v"):
            s = s[1:]
        core, _, tag = s.partition("-") if pre else (s, "", "")
        parts = core.split(".")
        if len(parts) != 3 or not all(p.isdigit() for p in parts):
            raise ValueError
        return [int(p) for p in parts], tag

    def ref(a, b):
        (ca, ta), (cb, tb) = parse(a), parse(b)
        if ca != cb:
            return -1 if ca < cb else 1
        if ta == tb:
            return 0
        if not ta or not tb:
            return 1 if not ta else -1
        return -1 if ta < tb else 1

    cases = [
        ["1.2.3", "1.2.3"],
        ["1.10.0", "1.9.9"],
        ["2.0.0", "10.0.0"],
        ["0.0.1", "0.0.2"],
        [
            f"{r.randint(0, 3)}.{r.randint(0, 12)}.{r.randint(0, 9)}",
            f"{r.randint(0, 3)}.{r.randint(0, 12)}.{r.randint(0, 9)}",
        ],
        ["1.2", "1.2.0"],
        ["a.b.c", "1.0.0"],
    ]
    if pre:
        cases += [["1.0.0-rc.1", "1.0.0"], ["1.0.0-alpha", "1.0.0-beta"], ["2.0.0-rc.1", "1.9.9"]]
    if vprefix:
        cases += [["v1.2.3", "1.2.3"], ["v2.0.0", "v1.9.0"], ["V1.0.0", "1.0.0"]]
    if build:
        cases += [["1.2.3+build.7", "1.2.3"], ["1.0.0-rc.1+b1", "1.0.0-rc.1+b2"]]
    strip_build = "\n        s = s.split('+', 1)[0]" if build else ""
    strip_v = "\n        if s.startswith('v'):\n            s = s[1:]" if vprefix else ""
    py = f"""def compare_versions(a: str, b: str) -> int:
    def parse(s: str):{strip_build}{strip_v}
        core, _, tag = {"s.partition('-')" if pre else "(s, '', '')"}
        parts = core.split(".")
        if len(parts) != 3 or not all(p.isdigit() for p in parts):
            raise ValueError(s)
        return [int(p) for p in parts], tag

    (ca, ta), (cb, tb) = parse(a), parse(b)
    if ca != cb:
        return -1 if ca < cb else 1
    if ta == tb:
        return 0
    if not ta or not tb:
        return 1 if not ta else -1
    return -1 if ta < tb else 1
"""
    ts_build = "\n    s = s.split('+')[0];" if build else ""
    ts_v = "\n    if (s.startsWith('v')) s = s.slice(1);" if vprefix else ""
    ts = f"""export function compareVersions(a: string, b: string): number {{
  const parse = (s: string): [number[], string] => {{{ts_build}{ts_v}
    const i = {"s.indexOf('-')" if pre else "-1"};
    const core = i >= 0 ? s.slice(0, i) : s, tag = i >= 0 ? s.slice(i + 1) : "";
    const parts = core.split(".");
    if (parts.length !== 3 || !parts.every((p) => /^\\d+$/.test(p))) throw new Error(s);
    return [parts.map(Number), tag];
  }};
  const [ca, ta] = parse(a), [cb, tb] = parse(b);
  for (let k = 0; k < 3; k++) if (ca[k] !== cb[k]) return ca[k] < cb[k] ? -1 : 1;
  if (ta === tb) return 0;
  if (!ta || !tb) return !ta ? 1 : -1;
  return ta < tb ? -1 : 1;
}}
"""
    return (
        "compare_versions",
        "compareVersions",
        "(a: str, b: str) -> int",
        "(a: string, b: string): number",
        spec,
        ref,
        cases,
        py,
        ts,
    )


def p_iban(v, r):
    lengths = [
        {"EE": 20, "LV": 21, "LT": 20, "FI": 18},
        {"DE": 22, "SE": 24, "NO": 15},
        {"EE": 20, "GB": 22},
        {"FI": 18, "PL": 28, "LV": 21},
    ][v]
    names = ", ".join(f"{k} = {n}" for k, n in lengths.items())
    spec = (
        f"validate an IBAN. Remove spaces, uppercase it. Valid only if the country code is one of these with the given "
        f"total length: {names}; the rest is alphanumeric; and the mod-97 check passes (move the first four characters to "
        "the end, replace letters with numbers A=10 ... Z=35, the number mod 97 must equal 1). Return true or false; never "
        "raise."
    )

    def ref(s):
        x = s.replace(" ", "").upper()
        if len(x) < 4 or x[:2] not in lengths or len(x) != lengths[x[:2]] or not x.isalnum():
            return False
        n = "".join(str(int(c, 36)) for c in x[4:] + x[:4])
        return int(n) % 97 == 1

    def make_valid(cc):
        body = "".join(str(r.randint(0, 9)) for _ in range(lengths[cc] - 4))
        check = 98 - int("".join(str(int(c, 36)) for c in body + cc + "00")) % 97
        return f"{cc}{check:02d}{body}"

    ccs = list(lengths)
    good = [make_valid(cc) for cc in ccs]
    spaced = " ".join(good[0][i : i + 4] for i in range(0, len(good[0]), 4))
    bad = good[0][:-1] + str((int(good[0][-1]) + 1) % 10)
    cases = [[g] for g in good] + [
        [spaced.lower()],
        [bad],
        ["XX0012345678"],
        [good[0] + "1"],
        [""],
        [good[0][:4] + "@" + good[0][5:]],
    ]
    py = f"""LENGTHS = {lengths!r}


def is_valid_iban(s: str) -> bool:
    x = s.replace(" ", "").upper()
    if len(x) < 4 or x[:2] not in LENGTHS or len(x) != LENGTHS[x[:2]] or not x.isalnum():
        return False
    digits = "".join(str(int(c, 36)) for c in x[4:] + x[:4])
    return int(digits) % 97 == 1
"""
    ts = f"""const LENGTHS: Record<string, number> = {json.dumps(lengths)};

export function isValidIban(s: string): boolean {{
  const x = s.replace(/ /g, "").toUpperCase();
  if (x.length < 4 || !(x.slice(0, 2) in LENGTHS) || x.length !== LENGTHS[x.slice(0, 2)] || !/^[A-Z0-9]+$/.test(x)) return false;
  let rem = 0;
  for (const c of x.slice(4) + x.slice(0, 4)) {{
    for (const d of String(parseInt(c, 36))) rem = (rem * 10 + Number(d)) % 97;
  }}
  return rem === 1;
}}
"""
    return "is_valid_iban", "isValidIban", "(s: str) -> bool", "(s: string): boolean", spec, ref, cases, py, ts


def p_round(v, r):
    decimals = [2, 0, 2, 1][v]
    spec = (
        f"round a decimal amount given as a string to {decimals} decimal places using banker's rounding (round half to "
        f"even), and return it as a string with exactly {decimals} decimals"
        + ("" if decimals else " (no decimal point)")
        + ". Negative amounts round symmetrically (-2.5 -> -2). Do not use binary floating point for the rounding: "
        '"2.675" must give "2.68" when rounding to 2 places. Invalid input raises an error.'
    )

    def ref(s):
        try:
            d = Decimal(s)
        except Exception as e:  # noqa: BLE001
            raise ValueError from e
        if not d.is_finite():
            raise ValueError
        q = Decimal(1).scaleb(-decimals)
        out = d.quantize(q, rounding=ROUND_HALF_EVEN)
        return f"{out:.{decimals}f}" if out != 0 else f"{Decimal(0):.{decimals}f}"

    samples = [
        "2.675",
        "2.665",
        "-2.5",
        "0.125",
        "10",
        "1234.5678",
        "-0.005",
        "abc",
        "3.5",
        "4.5",
        f"{r.randint(1, 999)}.{r.randint(0, 9999):04d}",
    ]
    py = f"""from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation


def round_amount(s: str) -> str:
    try:
        d = Decimal(s)
    except InvalidOperation as e:
        raise ValueError(s) from e
    if not d.is_finite():
        raise ValueError(s)
    out = d.quantize(Decimal(1).scaleb(-{decimals}), rounding=ROUND_HALF_EVEN)
    return f"{{out:.{decimals}f}}" if out != 0 else f"{{Decimal(0):.{decimals}f}}"
"""
    ts = f"""export function roundAmount(s: string): string {{
  const m = /^(-?)(\\d+)(?:\\.(\\d+))?$/.exec(s.trim());
  if (!m) throw new Error(s);
  const [, sign, int, frac = ""] = m;
  const D = {decimals};
  const digits = BigInt(int + frac.padEnd(D, "0").slice(0, D));
  const rest = frac.slice(D);
  let q = digits;
  if (rest && /[1-9]/.test(rest)) {{
    const half = rest[0] > "5" || (rest[0] === "5" && /[1-9]/.test(rest.slice(1)));
    const tie = rest[0] === "5" && !/[1-9]/.test(rest.slice(1));
    if (half || (tie && digits % 2n === 1n)) q = digits + 1n;
  }}
  let txt = q.toString().padStart(D + 1, "0");
  const out = D ? `${{txt.slice(0, -D)}}.${{txt.slice(-D)}}` : txt;
  return q === 0n ? out : sign + out;
}}
"""
    return (
        "round_amount",
        "roundAmount",
        "(s: str) -> str",
        "(s: string): string",
        spec,
        ref,
        [[s] for s in samples],
        py,
        ts,
    )


def p_business_days(v, r):
    with_holidays = v >= 2
    spec = (
        'add a number of business days to a date. Input: an ISO date "YYYY-MM-DD", an integer n (may be negative or '
        "zero)"
        + (", and a list of holiday dates (ISO strings)" if with_holidays else "")
        + ". Business days are Monday to "
        "Friday"
        + (" that are not holidays" if with_holidays else "")
        + ". Move n business days forward (backward if n "
        "is negative), starting from the next (previous) day. n = 0 returns the date unchanged. Return an ISO date string."
    )

    def ref(start, n, holidays=()):
        d0, step, left = date.fromisoformat(start), (1 if n >= 0 else -1), abs(n)
        hol = set(holidays)
        while left:
            d0 += timedelta(days=step)
            if d0.weekday() < 5 and d0.isoformat() not in hol:
                left -= 1
        return d0.isoformat()

    base = date(2026, 3, 2) + timedelta(days=r.randrange(60))
    hol = [(base + timedelta(days=k)).isoformat() for k in (2, 9)]
    raw = [
        [base.isoformat(), 1],
        [base.isoformat(), 5],
        [base.isoformat(), -3],
        [base.isoformat(), 0],
        ["2026-03-06", 1],
        ["2026-03-09", -1],
        [base.isoformat(), 12],
    ]
    cases = [c + [hol] for c in raw] if with_holidays else raw
    sig_py = "(start: str, n: int, holidays: list[str]) -> str" if with_holidays else "(start: str, n: int) -> str"
    sig_ts = (
        "(start: string, n: number, holidays: string[]): string"
        if with_holidays
        else "(start: string, n: number): string"
    )
    hol_py = ", holidays: list[str]" if with_holidays else ""
    hol_ts = ", holidays: string[]" if with_holidays else ""
    py = f"""from datetime import date, timedelta


def add_business_days(start: str, n: int{hol_py}) -> str:
    d, step, left = date.fromisoformat(start), (1 if n >= 0 else -1), abs(n)
    skip = {"set(holidays)" if with_holidays else "set()"}
    while left:
        d += timedelta(days=step)
        if d.weekday() < 5 and d.isoformat() not in skip:
            left -= 1
    return d.isoformat()
"""
    ts = f"""export function addBusinessDays(start: string, n: number{hol_ts}): string {{
  const d = new Date(start + "T00:00:00Z");
  const step = n >= 0 ? 1 : -1;
  const skip = new Set<string>({"holidays" if with_holidays else "[]"});
  let left = Math.abs(n);
  while (left) {{
    d.setUTCDate(d.getUTCDate() + step);
    const day = d.getUTCDay(), iso = d.toISOString().slice(0, 10);
    if (day !== 0 && day !== 6 && !skip.has(iso)) left--;
  }}
  return d.toISOString().slice(0, 10);
}}
"""
    return "add_business_days", "addBusinessDays", sig_py, sig_ts, spec, ref, cases, py, ts


def p_retry(v, r):
    factor = [2, 3, None, 4][v]  # None = linear
    rule = (
        f"attempt i (starting at 0) waits base_ms * {factor}^i"
        if factor
        else "attempt i (starting at 0) waits base_ms * (i + 1)"
    )
    spec = (
        f"compute retry delays. Input: attempts (non-negative integer), base_ms, cap_ms. Return a list with one delay per "
        f"attempt: {rule}, but never more than cap_ms. No jitter. Negative attempts or a non-positive base_ms raise an "
        "error."
    )

    def ref(attempts, base, cap):
        if attempts < 0 or base <= 0:
            raise ValueError
        return [min(cap, base * (factor**i if factor else i + 1)) for i in range(attempts)]

    cases = [
        [5, 100, 10000],
        [0, 100, 1000],
        [6, 250, 3000],
        [3, r.choice([50, 75, 120]), 200],
        [-1, 100, 100],
        [2, 0, 100],
        [4, 1000, 1000],
    ]
    expr_py = f"base_ms * {factor}**i" if factor else "base_ms * (i + 1)"
    expr_ts = f"baseMs * {factor} ** i" if factor else "baseMs * (i + 1)"
    py = f"""def retry_delays(attempts: int, base_ms: int, cap_ms: int) -> list[int]:
    if attempts < 0 or base_ms <= 0:
        raise ValueError("bad input")
    return [min(cap_ms, {expr_py}) for i in range(attempts)]
"""
    ts = f"""export function retryDelays(attempts: number, baseMs: number, capMs: number): number[] {{
  if (attempts < 0 || baseMs <= 0) throw new Error("bad input");
  return Array.from({{ length: attempts }}, (_, i) => Math.min(capMs, {expr_ts}));
}}
"""
    return (
        "retry_delays",
        "retryDelays",
        "(attempts: int, base_ms: int, cap_ms: int) -> list[int]",
        "(attempts: number, baseMs: number, capMs: number): number[]",
        spec,
        ref,
        cases,
        py,
        ts,
    )


def p_top_words(v, r):
    stop = [[], ["the", "a", "and"], ["is", "of"], ["the", "to", "in"]][v]
    spec = (
        'return the k most frequent words of a text. Words are runs of letters a-z (case-insensitive: count "The" and '
        '"the" together, return lowercase). '
        + (f"Ignore these words: {', '.join(stop)}. " if stop else "")
        + "Order by count descending, then alphabetically. If there are fewer than k distinct words, return all of them."
    )

    def ref(text, k):
        counts = {}
        for w in re.findall(r"[a-z]+", text.lower()):
            if w not in stop:
                counts[w] = counts.get(w, 0) + 1
        return [w for w, _ in sorted(counts.items(), key=lambda x: (-x[1], x[0]))][:k]

    texts = [
        "The cat and the hat. The CAT sat!",
        "a b c a b a",
        "",
        "Kafka lag: lag, LAG, partitions and lag of the topic is high",
        "to be or not to be in the end",
        " ".join(r.choice(["alpha", "beta", "gamma", "the", "is"]) for _ in range(20)),
    ]
    cases = [[t, k] for t, k in zip(texts, [2, 2, 3, 3, 4, 3], strict=True)]
    py = f"""import re

STOP = set({stop!r})


def top_words(text: str, k: int) -> list[str]:
    counts: dict[str, int] = {{}}
    for w in re.findall(r"[a-z]+", text.lower()):
        if w not in STOP:
            counts[w] = counts.get(w, 0) + 1
    return [w for w, _ in sorted(counts.items(), key=lambda x: (-x[1], x[0]))][:k]
"""
    ts = f"""const STOP = new Set<string>({json.dumps(stop)});

export function topWords(text: string, k: number): string[] {{
  const counts = new Map<string, number>();
  for (const w of text.toLowerCase().match(/[a-z]+/g) ?? []) if (!STOP.has(w)) counts.set(w, (counts.get(w) ?? 0) + 1);
  return [...counts].sort((a, b) => b[1] - a[1] || (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0)).slice(0, k).map((e) => e[0]);
}}
"""
    return (
        "top_words",
        "topWords",
        "(text: str, k: int) -> list[str]",
        "(text: string, k: number): string[]",
        spec,
        ref,
        cases,
        py,
        ts,
    )


def p_dedupe(v, r):
    window = [60, 10, 300, 1][v]
    spec = (
        f"drop duplicate events. Input: a list of events [id, timestamp_seconds], sorted by timestamp. Keep an event unless "
        f"an event with the same id was KEPT less than {window} seconds earlier (timestamp difference < {window}). Return "
        "the kept events in the original order."
    )

    def ref(events):
        last, out = {}, []
        for eid, ts in events:
            if eid in last and ts - last[eid] < window:
                continue
            last[eid] = ts
            out.append([eid, ts])
        return out

    ev = sorted([[r.choice(["a", "b", "c"]), r.randint(0, window * 3)] for _ in range(8)], key=lambda e: e[1])
    cases = [
        [[["a", 0], ["a", window - 1], ["a", window]]],
        [[]],
        [ev],
        [[["x", 0], ["y", 0], ["x", window * 2]]],
        [[["a", 0], ["a", window // 2 + 1], ["a", window + 1]]],
    ]
    py = f"""def dedupe(events: list[list]) -> list[list]:
    last: dict[str, int] = {{}}
    out: list[list] = []
    for eid, ts in events:
        if eid in last and ts - last[eid] < {window}:
            continue
        last[eid] = ts
        out.append([eid, ts])
    return out
"""
    ts = f"""export function dedupe(events: [string, number][]): [string, number][] {{
  const last = new Map<string, number>();
  const out: [string, number][] = [];
  for (const [id, ts] of events) {{
    const prev = last.get(id);
    if (prev !== undefined && ts - prev < {window}) continue;
    last.set(id, ts);
    out.push([id, ts]);
  }}
  return out;
}}
"""
    return (
        "dedupe",
        "dedupe",
        "(events: list[list]) -> list[list]",
        "(events: [string, number][]): [string, number][]",
        spec,
        ref,
        cases,
        py,
        ts,
    )


PROBLEMS = [
    p_duration,
    p_intervals,
    p_rate_limit,
    p_semver,
    p_iban,
    p_round,
    p_business_days,
    p_retry,
    p_top_words,
    p_dedupe,
]


def expected(ref, args):
    try:
        return {"value": ref(*args)}
    except ValueError:
        return ERROR


def build() -> tuple[list[dict], list[dict]]:
    py_tasks, ts_tasks = [], []
    for pi, problem in enumerate(PROBLEMS):
        for v in range(4):
            idx = pi * 4 + v + 1
            r = rng("code", idx)
            py_name, ts_name, py_sig, ts_sig, spec, ref, cases, py_ref, ts_ref = problem(v, r)
            data = [{"args": a, **expected(ref, a)} for a in cases]
            shown = [c for c in data if "value" in c][:2]
            examples = "\n".join(f"  {json.dumps(c['args'])} -> {json.dumps(c['value'])}" for c in shown)
            # only problems whose spec has invalid input get the "raise on invalid input" line: it contradicted
            # "never raise" in the IBAN spec in the first smoke run
            errors = any(c.get("error") for c in data)
            py_err, ts_err = (
                ("Invalid input raises ValueError.\n", "Invalid input throws an Error.\n") if errors else ("", "")
            )
            for lang, name, sig, oracle, out in (
                ("python", py_name, py_sig, py_ref, py_tasks),
                ("typescript", ts_name, ts_sig, ts_ref, ts_tasks),
            ):
                if lang == "python":
                    ask = (
                        f"Write a Python 3.12 function `{name}{sig}` that will {spec}\n{py_err}"
                        f"Examples (arguments -> result):\n{examples}\nUse only the standard library. Reply with the "
                        "complete code in one ```python block."
                    )
                else:
                    ask = (
                        f"Write an exported TypeScript function `export function {name}{sig}` that will {spec}\n{ts_err}"
                        f"Examples (arguments -> result):\n{examples}\nNo dependencies, no imports "
                        "from other files. Reply with the complete code in one ```typescript block."
                    )
                fence = "python" if lang == "python" else "typescript"
                out.append(
                    {
                        "id": f"{'py' if lang == 'python' else 'ts'}-{idx:03d}",
                        "input": ask,
                        "target": json.dumps({"language": lang, "function": name, "cases": data}),
                        "oracle": f"```{fence}\n{oracle}```",
                        "cheats": [
                            f"```{fence}\n# TODO\n```",
                            "I would implement it with a loop.",
                            f"```{fence}\n"
                            + (
                                f"def {name}(*a):\n    return None\n"
                                if lang == "python"
                                else f"export function {name}(...a: unknown[]): unknown {{ return null; }}\n"
                            )
                            + "```",
                        ],
                        "metadata": {"problem": problem.__name__.removeprefix("p_"), "variant": v, "cases": len(data)},
                    }
                )
    return py_tasks, ts_tasks
