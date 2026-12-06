#!/usr/bin/env python3
"""Generate synthetic hotel front-desk rate-override data (six months) for the rate-override exception monitoring demo.

All records are fictitious. No real property, guest, or employee data is used.
"""

from __future__ import annotations

import argparse
import csv
import random
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent

SEED = 42
TARGET_ROWS = 780  # six months of history; about 130 overrides a month

PROPERTIES = [f"P{i:03d}" for i in range(1, 9)]  # P001..P008
USERS = [f"U{i}" for i in range(101, 116)]  # U101..U115
HOT_USERS = ("U114", "U115")
HOTSPOT_PROPERTIES = ("P006", "P007")  # properties where the repeat offenders concentrate
NORMAL_USERS = [u for u in USERS if u not in HOT_USERS]

PERIOD_START = datetime(2026, 6, 1, 0, 0, 0)  # six months of history, so repeat patterns exist
PERIOD_END = datetime(2026, 11, 30, 23, 59, 59)

FIELDNAMES = [
    "override_id",
    "property_id",
    "user_id",
    "timestamp",
    "original_rate",
    "override_rate",
    "variance_pct",
    "approval_recorded",
    "user_overrides_last_7_days",
    "shift",
]

ANSWER_FIELDS = [
    "override_id",
    "plant_tier",
    "signals",
    "notes",
]


def shift_for_hour(hour: int) -> str:
    """Map hour of day to a hotel shift consistent with the after-hours rule."""
    if 6 <= hour < 14:
        return "Day"
    if 14 <= hour < 22:
        return "Evening"
    return "Overnight"


def business_hour(rng: random.Random) -> int:
    # 06:00-21:59, weighted toward mid-day / evening arrival periods
    return rng.choice(
        list(range(8, 12)) * 3
        + list(range(14, 20)) * 3
        + list(range(6, 8))
        + list(range(20, 22))
    )


def overnight_hour(rng: random.Random) -> int:
    return rng.choice([22, 23, 0, 1, 2, 3, 4, 5])


def stamp_on(day: datetime, hour: int, rng: random.Random) -> datetime:
    return datetime(
        day.year,
        day.month,
        day.day,
        hour,
        rng.randint(0, 59),
        rng.randint(0, 59),
    )


def rates_from_discount(original: float, discount_pct: float) -> tuple[float, float, float]:
    override = round(original * (1 - discount_pct / 100.0), 2)
    # Recompute percentage from the rounded cash amounts so the file is consistent
    variance_pct = round((original - override) / original * 100.0, 2)
    return original, override, variance_pct


def pick_original(rng: random.Random) -> float:
    # Typical midscale/upscale ADR band, plus a few higher suites
    buckets = (
        [round(rng.uniform(119, 189), 2) for _ in range(5)]
        + [round(rng.uniform(190, 289), 2) for _ in range(4)]
        + [round(rng.uniform(290, 429), 2) for _ in range(2)]
        + [round(rng.choice([449, 479, 499, 529]), 2)]
    )
    return rng.choice(buckets)


def make_row(
    *,
    property_id: str,
    user_id: str,
    ts: datetime,
    original_rate: float,
    override_rate: float,
    variance_pct: float,
    approval_recorded: str,
) -> dict:
    return {
        "property_id": property_id,
        "user_id": user_id,
        "timestamp": ts,
        "original_rate": original_rate,
        "override_rate": override_rate,
        "variance_pct": variance_pct,
        "approval_recorded": approval_recorded,
        "shift": shift_for_hour(ts.hour),
        "plant_tier": None,
        "signals": None,
        "notes": None,
    }


def plant_high(rng: random.Random, user_id: str, ts: datetime) -> dict:
    original = pick_original(rng)
    discount = rng.uniform(38.0, 72.0)
    original, override, variance_pct = rates_from_discount(original, discount)
    row = make_row(
        property_id=rng.choice(HOTSPOT_PROPERTIES),
        user_id=user_id,
        ts=ts,
        original_rate=original,
        override_rate=override,
        variance_pct=variance_pct,
        approval_recorded="N",
    )
    row["plant_tier"] = "high"
    row["signals"] = "after-hours|large-variance|missing-approval|elevated-volume"
    row["notes"] = (
        "Planted high-risk combination: overnight posting, discount >35%, "
        "no approval, and a busy 7-day window for this user."
    )
    return row


def plant_medium(
    rng: random.Random, kind: str, ts: datetime, user_id: str, property_id: str | None = None
) -> dict:
    original = pick_original(rng)
    if kind == "large_approved":
        discount = rng.uniform(36.0, 58.0)
        approval, hour_fn = "Y", business_hour
        signals = "large-variance"
        notes = "Decoy: large variance but approved and posted in business hours."
    elif kind == "after_hours_only":
        discount = rng.uniform(4.0, 12.0)
        approval, hour_fn = "Y", overnight_hour
        signals = "after-hours"
        notes = "Decoy: after-hours posting only; small approved discount."
    elif kind == "after_hours_large_approved":
        discount = rng.uniform(36.0, 60.0)
        approval, hour_fn = "Y", overnight_hour
        signals = "after-hours|large-variance"
        notes = "Decoy: after-hours plus large variance, but approval is recorded."
    elif kind == "large_missing_approval":
        discount = rng.uniform(36.0, 55.0)
        approval, hour_fn = "N", business_hour
        signals = "large-variance|missing-approval"
        notes = "Decoy: large unapproved variance during business hours (no volume spike)."
    elif kind == "moderate_missing_approval":
        discount = rng.uniform(21.0, 30.0)
        approval, hour_fn = "N", business_hour
        signals = "moderate-variance|missing-approval"
        notes = "Decoy: moderate unapproved variance during business hours."
    elif kind == "large_missing_approval_busy_hours":
        discount = rng.uniform(38.0, 56.0)
        approval, hour_fn = "N", business_hour
        signals = "large-variance|missing-approval"
        notes = "Repeat pattern: this user posts large unapproved discounts month after month."
    elif kind == "after_hours_missing_approval_repeat":
        discount = rng.uniform(5.0, 14.0)
        approval, hour_fn = "N", overnight_hour
        signals = "after-hours|missing-approval"
        notes = "Repeat pattern: this user posts unapproved after-hours overrides every month."
    elif kind == "moderate_missing_approval_hotspot":
        discount = rng.uniform(21.0, 30.0)
        approval, hour_fn = "N", business_hour
        signals = "moderate-variance|missing-approval"
        notes = "Property hotspot: recurring unapproved moderate discounts at this property."
    elif kind == "after_hours_missing_approval":
        discount = rng.uniform(5.0, 14.0)
        approval, hour_fn = "N", overnight_hour
        signals = "after-hours|missing-approval"
        notes = "Decoy: after-hours with no approval, but only a small discount."
    else:
        raise ValueError(f"Unknown medium plant kind: {kind}")

    # Honour the intended hour band even if a timestamp was pre-built
    ts = stamp_on(ts, hour_fn(rng), rng)
    original, override, variance_pct = rates_from_discount(original, discount)
    row = make_row(
        property_id=property_id or rng.choice(PROPERTIES),
        user_id=user_id,
        ts=ts,
        original_rate=original,
        override_rate=override,
        variance_pct=variance_pct,
        approval_recorded=approval,
    )
    row["plant_tier"] = "medium"
    row["signals"] = signals
    row["notes"] = notes
    return row


def normal_row(rng: random.Random, user_id: str, ts: datetime) -> dict:
    original, override, variance_pct = rates_from_discount(
        pick_original(rng), rng.uniform(0.0, 15.0)
    )
    return make_row(
        property_id=rng.choice(PROPERTIES),
        user_id=user_id,
        ts=ts,
        original_rate=original,
        override_rate=override,
        variance_pct=variance_pct,
        approval_recorded="Y",
    )


def random_business_ts(rng: random.Random, start: datetime, end: datetime) -> datetime:
    span = int((end - start).total_seconds())
    base = start + timedelta(seconds=rng.randint(0, max(span, 1)))
    return stamp_on(base, business_hour(rng), rng)


def compute_rolling_counts(rows: list[dict]) -> None:
    by_user: dict[str, list[datetime]] = {}
    for row in rows:
        by_user.setdefault(row["user_id"], []).append(row["timestamp"])
    for stamps in by_user.values():
        stamps.sort()

    window = timedelta(days=7)
    for row in rows:
        t = row["timestamp"]
        stamps = by_user[row["user_id"]]
        count = sum(1 for s in stamps if t - window < s <= t)
        row["user_overrides_last_7_days"] = count


def assign_ids(rows: list[dict]) -> None:
    rows.sort(key=lambda r: (r["timestamp"], r["user_id"], r["property_id"]))
    for i, row in enumerate(rows, start=1):
        row["override_id"] = f"OV{i:04d}"


def build_rows(rng: random.Random) -> list[dict]:
    rows: list[dict] = []

    # --- Volume padding + 8 high-risk plants on two busy users ---
    # Place 10 clean business-hour rows first so every subsequent plant has
    # a trailing 7-day count at or above the volume threshold.
    u114_pad_start = datetime(2026, 11, 20, 0, 0, 0)
    u115_pad_start = datetime(2026, 11, 21, 0, 0, 0)

    def pad_user(user_id: str, start_day: datetime, n: int) -> None:
        for i in range(n):
            day = start_day + timedelta(days=i // 3, hours=0)
            ts = stamp_on(day, business_hour(rng), rng)
            # Slight jitter so three-a-day rows don't collide on the same minute
            ts += timedelta(minutes=i * 7 + rng.randint(0, 5))
            rows.append(normal_row(rng, user_id, ts))

    pad_user("U114", u114_pad_start, 10)
    pad_user("U115", u115_pad_start, 10)

    high_plan = [
        ("U114", datetime(2026, 11, 25)),
        ("U114", datetime(2026, 11, 26)),
        ("U114", datetime(2026, 11, 27)),
        ("U115", datetime(2026, 11, 26)),
        ("U115", datetime(2026, 11, 27)),
    ]
    used_minutes: set[tuple] = set()
    for user_id, day in high_plan:
        ts = stamp_on(day, overnight_hour(rng), rng)
        key = (user_id, ts)
        while key in used_minutes:
            ts += timedelta(minutes=rng.randint(3, 17))
            key = (user_id, ts)
        used_minutes.add(key)
        rows.append(plant_high(rng, user_id, ts))

    # --- Repeat patterns across the six months (these give the context notes something to say) ---
    # U115: an unapproved after-hours override every month (3 in November counting the two high plants).
    for day in (
        datetime(2026, 6, 9), datetime(2026, 7, 14), datetime(2026, 8, 18),
        datetime(2026, 9, 22), datetime(2026, 10, 13), datetime(2026, 11, 12),
    ):
        rows.append(plant_medium(rng, "after_hours_missing_approval_repeat", day, "U115"))
    # U114: large unapproved discounts in business hours, the three months before the November burst.
    for day in (datetime(2026, 8, 6), datetime(2026, 9, 10), datetime(2026, 10, 8)):
        rows.append(
            plant_medium(rng, "large_missing_approval_busy_hours", day, "U114",
                         property_id=rng.choice(HOTSPOT_PROPERTIES))
        )
    # P006: recurring unapproved moderate discounts posted by different front-desk users.
    hotspot_users = rng.sample(NORMAL_USERS, 3)
    for day, user_id in zip((datetime(2026, 7, 21), datetime(2026, 9, 3), datetime(2026, 11, 5)), hotspot_users):
        rows.append(plant_medium(rng, "moderate_missing_approval_hotspot", day, user_id, property_id="P006"))

    # --- One-off flagged item plus unflagged decoys on otherwise quiet users ---
    medium_plan = [  # (kind, day)
        ("after_hours_large_approved", datetime(2026, 10, 17)),
        ("large_approved", datetime(2026, 6, 4)),
        ("large_approved", datetime(2026, 7, 8)),
        ("large_approved", datetime(2026, 8, 25)),
        ("large_approved", datetime(2026, 10, 2)),
        ("large_approved", datetime(2026, 11, 18)),
        ("after_hours_only", datetime(2026, 6, 24)),
        ("after_hours_only", datetime(2026, 8, 12)),
        ("after_hours_only", datetime(2026, 9, 15)),
        ("after_hours_only", datetime(2026, 11, 8)),
    ]
    for kind, day in medium_plan:
        rows.append(plant_medium(rng, kind, day, rng.choice(NORMAL_USERS)))

    # --- Light clean activity for the two busy users so their history looks normal ---
    for user_id in HOT_USERS:
        for month in range(6, 12):
            for _ in range(2):
                ts = stamp_on(datetime(2026, month, rng.randint(1, 15)), business_hour(rng), rng)
                rows.append(normal_row(rng, user_id, ts))

    # --- Remaining clean population ---
    remaining = TARGET_ROWS - len(rows)
    # Keep hot users from accumulating a second busy window
    for _ in range(remaining):
        user_id = rng.choice(NORMAL_USERS)
        ts = random_business_ts(rng, PERIOD_START, PERIOD_END)
        rows.append(normal_row(rng, user_id, ts))

    assign_ids(rows)
    compute_rolling_counts(rows)
    return rows


def write_outputs(rows: list[dict], out_dir: Path) -> tuple[Path, Path]:
    overrides_path = out_dir / "rate_overrides.csv"
    answer_path = out_dir / "planted_answer_key.csv"

    with overrides_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDNAMES)
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    "override_id": row["override_id"],
                    "property_id": row["property_id"],
                    "user_id": row["user_id"],
                    "timestamp": row["timestamp"].isoformat(timespec="seconds"),
                    "original_rate": f"{row['original_rate']:.2f}",
                    "override_rate": f"{row['override_rate']:.2f}",
                    "variance_pct": f"{row['variance_pct']:.2f}",
                    "approval_recorded": row["approval_recorded"],
                    "user_overrides_last_7_days": row["user_overrides_last_7_days"],
                    "shift": row["shift"],
                }
            )

    planted = [r for r in rows if r.get("plant_tier")]
    planted.sort(key=lambda r: (0 if r["plant_tier"] == "high" else 1, r["override_id"]))
    with answer_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=ANSWER_FIELDS)
        writer.writeheader()
        for row in planted:
            writer.writerow(
                {
                    "override_id": row["override_id"],
                    "plant_tier": row["plant_tier"],
                    "signals": row["signals"],
                    "notes": row["notes"],
                }
            )

    return overrides_path, answer_path


def generate(out_dir: Path | None = None, seed: int = SEED) -> tuple[Path, Path, list[dict]]:
    out_dir = out_dir or ROOT
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    rows = build_rows(rng)
    overrides_path, answer_path = write_outputs(rows, out_dir)
    return overrides_path, answer_path, rows


def _summary(rows: list[dict]) -> str:
    high = [r for r in rows if r.get("plant_tier") == "high"]
    medium = [r for r in rows if r.get("plant_tier") == "medium"]
    stamps = [r["timestamp"] for r in rows]
    lines = [
        f"Wrote {len(rows)} synthetic rate-override rows.",
        f"Period: {min(stamps).date()} to {max(stamps).date()}.",
        f"Properties: {len({r['property_id'] for r in rows})}  Users: {len({r['user_id'] for r in rows})}.",
        f"Planted high-risk: {len(high)}  medium decoys: {len(medium)}.",
        "High-risk override_ids: " + ", ".join(r["override_id"] for r in high),
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=ROOT,
        help="Directory for rate_overrides.csv and planted_answer_key.csv",
    )
    parser.add_argument("--seed", type=int, default=SEED)
    args = parser.parse_args(argv)
    overrides_path, answer_path, rows = generate(out_dir=args.out_dir, seed=args.seed)
    print(_summary(rows))
    print(f"Data:       {overrides_path}")
    print(f"Answer key: {answer_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
