"""Shared helpers for the task generators. Generators are deterministic: same code, same tasks."""

import json
import random
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKS = ROOT / "packs"


def rng(pack: str, index: int) -> random.Random:
    """One RNG per task: adding a task never changes the others."""
    return random.Random(f"{pack}:{index}")


def money(x: float | Decimal) -> Decimal:
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def fmt(x: Decimal, decimal: str = ".", thousands: str = "") -> str:
    sign = "-" if x < 0 else ""
    whole, frac = f"{abs(x):.2f}".split(".")
    if thousands:
        groups = []
        while len(whole) > 3:
            groups.insert(0, whole[-3:])
            whole = whole[:-3]
        whole = thousands.join([whole, *groups])
    return f"{sign}{whole}{decimal}{frac}"


def write_pack(name: str, tasks: list[dict]) -> Path:
    root = PACKS / name
    root.mkdir(parents=True, exist_ok=True)
    with open(root / "tasks.jsonl", "w", encoding="utf-8") as f:
        for t in tasks:
            f.write(json.dumps(t, ensure_ascii=False, sort_keys=True) + "\n")
    return root
