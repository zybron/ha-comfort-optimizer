#!/usr/bin/env python3
"""Compare the thermal model with and without stored heat on a home's samples.

Usage: python tools/model_eval.py SAMPLES_FILE [--from DATE] [--unit F|C]

SAMPLES_FILE is a copy of a zone's `.storage/comfort_optimizer.*.samples`
file. For every night from DATE (default: the third day of the data) both
models are fitted on the data before --fit-at (UTC, default 08:30, the home's
nightly refit) and print their 7-day error; each is then scored on the
4-hour forecasts of the following day, which it did not see.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

_INTEGRATION = Path(__file__).resolve().parents[1] / "custom_components" / "comfort_optimizer"
sys.path.insert(0, str(_INTEGRATION))
try:
    from core.model import fit_thermal, rollout_rmse
    from core.types import Sample
    from core.validation import UNIT_C, UNIT_F
finally:
    sys.path.remove(str(_INTEGRATION))

DAY = timedelta(days=1)


@dataclass(frozen=True)
class Night:
    day: date
    fit_simple: float  # the fit's own 7-day RMSE
    fit_new: float
    next_simple: float  # RMSE on the following day
    next_new: float


@dataclass(frozen=True)
class Result:
    nights: list[Night]
    simple: float  # RMSE over all scored days
    new: float
    ratio: float
    worst_difference: float  # the largest new - simple on one day


def read_samples(path: str | Path) -> list[Sample]:
    """The samples of a store file, sorted by time."""
    rows = json.loads(Path(path).read_text(encoding="utf-8"))["data"]["samples"]
    return sorted(
        (Sample(datetime.fromisoformat(row[0]), *row[1:]) for row in rows),
        key=lambda s: s.t,
    )


def evaluate(
    samples: list[Sample], unit: str, first: str | None = None, fit_at: str = "08:30"
) -> Result:
    """Fit both models every night and score each on the following day."""
    cu = UNIT_C if unit.upper().endswith("C") else UNIT_F
    if not samples:
        raise ValueError("no samples")
    day = date.fromisoformat(first) if first else samples[0].t.date() + 2 * DAY
    at = time.fromisoformat(fit_at)
    nights: list[Night] = []
    while (now := datetime.combine(day, at, UTC)) < samples[-1].t:
        past = [s for s in samples if s.t < now]
        upto = [s for s in samples if s.t < now + DAY]
        simple = fit_thermal(past, now, unit=cu, use_stored_heat=False)
        new = fit_thermal(past, now, unit=cu)
        if simple is not None and new is not None and simple.rmse and new.rmse is not None:
            a = rollout_rmse(simple, upto, days=1)
            b = rollout_rmse(new, upto, days=1)
            # A day without a whole forecast window after the fit is not scored.
            if a is not None and b is not None and upto[-1].t >= now + timedelta(hours=4):
                nights.append(Night(day, simple.rmse, new.rmse, a, b))
        day += DAY
    if not nights:
        raise ValueError("no night has both enough data to fit and a day to score")

    def pooled(values: list[float]) -> float:
        return math.sqrt(sum(v * v for v in values) / len(values))

    old = pooled([n.next_simple for n in nights])
    new_all = pooled([n.next_new for n in nights])
    return Result(
        nights,
        old,
        new_all,
        new_all / old,
        max(n.next_new - n.next_simple for n in nights),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="model_eval.py", description=(__doc__ or "").partition("\n")[0]
    )
    parser.add_argument("samples", help="a zone's .samples store file")
    parser.add_argument("--from", dest="first", help="first night, YYYY-MM-DD")
    parser.add_argument("--unit", default="F", choices=["F", "C"])
    parser.add_argument("--fit-at", default="08:30", help="nightly fit time, UTC")
    args = parser.parse_args(argv)
    try:
        result = evaluate(read_samples(args.samples), args.unit, args.first, args.fit_at)
    except (OSError, ValueError, KeyError, TypeError) as err:
        print(f"model_eval: {err}", file=sys.stderr)
        return 2
    print("night       7-day RMSE        next day RMSE")
    print("            without  with     without  with")
    for n in result.nights:
        print(
            f"{n.day}  {n.fit_simple:7.2f}  {n.fit_new:4.2f}"
            f"     {n.next_simple:7.2f}  {n.next_new:4.2f}"
        )
    print(
        f"walk-forward RMSE: without {result.simple:.3f}, with {result.new:.3f}, "
        f"ratio {result.ratio:.2f}, worst day difference {result.worst_difference:+.2f}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
