"""Shared import runner used by every vendor importer.

A vendor module exposes ``cli(argv: list[str]) -> None`` and typically calls ``run`` with an
iterable of ``(key, thunk)`` pairs, where ``thunk()`` returns a validated ``Part``, returns
``None`` (not an in-scope listing), or raises ``Skip``/any exception (with a reason).
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable

from .. import store
from ..schema import Part

REPORT_DIR = Path(__file__).resolve().parents[3] / "data" / "reports"


class Skip(Exception):
    """An in-scope listing that cannot be imported (reason in message)."""


def run(vendor: str, items: Iterable[tuple[str, Callable[[], Part | None]]], verbose: bool = False,
        dry_run: bool = False) -> dict:
    seen: set[str] = set()
    reasons: Counter = Counter()
    examples: dict[str, list[str]] = {}
    ok = out_of_scope = 0
    for key, thunk in items:
        if key in seen:
            continue
        seen.add(key)
        try:
            part = thunk()
        except Exception as e:  # noqa: BLE001 - every skip is recorded with its reason
            msg = (str(e).split("\n")[0] or type(e).__name__)[:100]
            reasons[msg] += 1
            examples.setdefault(msg, [])
            if len(examples[msg]) < 5:
                examples[msg].append(key)
            if verbose:
                print(f"  skip {key}: {msg}", file=sys.stderr, flush=True)
            continue
        if part is None:
            out_of_scope += 1
            continue
        if not dry_run:
            store.save(part)
        ok += 1
        price = f'{part.offer.unit_price} {part.offer.currency}' if part.offer else 'spec only'
        print(f"  ok   {key}  {price}", file=sys.stderr, flush=True)
    report = {"vendor": vendor, "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "imported": ok, "out_of_scope": out_of_scope,
              "skipped": dict(reasons.most_common()), "skip_examples": examples}
    if not dry_run:
        REPORT_DIR.mkdir(parents=True, exist_ok=True)
        (REPORT_DIR / f"{vendor}.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    return report
