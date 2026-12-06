#!/usr/bin/env python3
"""Generate synthetic franchise royalty extracts for the royalty-exception audit agent demo.

Writes three monthly extracts (a pure-franchisor scenario) plus an answer key:
  franchisee_reported_revenue.csv  what each franchisee reported and paid
  crs_revenue.csv                  central reservation system (CRS) revenue and nights
                                   (a choiceEDGE-style system of record)
  contract_master.csv              royalty %, marketing fee %, exclusions, ramp-up terms
  planted_answer_key.csv           planted anomalies and decoys (reviewer use only)

All data is fictitious. No real brand, property, or franchisee is used.
A missing submission is modelled as a property-period with CRS activity but no row
in franchisee_reported_revenue.csv.
Five franchises carry recurring patterns (revenue mismatch, royalty-rate mismatch and three late filers)
so the history/context notes have real repeats to report.
"""

from __future__ import annotations

import argparse
import calendar
import csv
import random
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent

SEED = 20261204
FIRST_PERIOD = (2025, 11)
N_PERIODS = 12
N_PROPERTIES = 28

# Seasonality applied to occupancy (calendar month -> factor)
SEASON = {1: 0.88, 2: 0.92, 3: 1.00, 4: 1.03, 5: 1.07, 6: 1.12,
          7: 1.15, 8: 1.12, 9: 1.03, 10: 1.02, 11: 0.93, 12: 0.88}

TIER_RATES = {"Economy": [0.0500, 0.0525, 0.0550],
              "Midscale": [0.0550, 0.0575, 0.0600],
              "Upscale": [0.0600, 0.0625, 0.0650]}
TIER_ADR = {"Economy": (78, 112), "Midscale": (105, 150), "Upscale": (145, 215)}
TIER_ROOMS = {"Economy": (60, 130), "Midscale": (80, 180), "Upscale": (110, 240)}
MARKETING_CHOICES = [0.0200, 0.0225, 0.0250, 0.0300]

REPORTED_FIELDS = ["property_id", "period", "reported_room_revenue", "reported_room_nights",
                   "royalty_paid", "marketing_fee_paid", "submission_date"]
CRS_FIELDS = ["property_id", "period", "crs_room_revenue", "crs_room_nights"]
CONTRACT_FIELDS = ["property_id", "brand_tier", "royalty_rate", "marketing_fee_pct",
                   "excluded_revenue_category", "excluded_revenue_pct",
                   "ramp_up_discount_pct", "ramp_up_end_period",
                   "effective_start", "effective_end"]
KEY_FIELDS = ["property_id", "period", "plant_type", "expected_outcome", "notes"]


def make_periods() -> list[str]:
    y, m = FIRST_PERIOD
    out = []
    for _ in range(N_PERIODS):
        out.append(f"{y}-{m:02d}")
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return out


def due_date(period: str) -> date:
    y, m = map(int, period.split("-"))
    y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return date(y, m, 15)


def build_properties(rng: random.Random) -> list[dict]:
    props = []
    for i in range(1, N_PROPERTIES + 1):
        tier = rng.choices(["Economy", "Midscale", "Upscale"], weights=[3, 5, 3])[0]
        props.append({
            "property_id": f"F{i:03d}",
            "brand_tier": tier,
            "rooms": rng.randint(*TIER_ROOMS[tier]),
            "adr": round(rng.uniform(*TIER_ADR[tier]), 2),
            "base_occ": rng.uniform(0.60, 0.76),
            "royalty_rate": rng.choice(TIER_RATES[tier]),
            "marketing_fee_pct": rng.choice(MARKETING_CHOICES),
            "excluded_revenue_category": "",
            "excluded_revenue_pct": 0.0,
            "ramp_up_discount_pct": 0.0,
            "ramp_up_end_period": "",
            "effective_start": date(rng.randint(2014, 2023), rng.randint(1, 12), 1).isoformat(),
            "effective_end": "",
        })
    special = rng.sample(range(N_PROPERTIES), 9)
    for idx in special[:5]:  # contractual long-stay exclusion
        props[idx]["excluded_revenue_category"] = "Long-stay (30+ nights)"
        props[idx]["excluded_revenue_pct"] = round(rng.uniform(0.04, 0.09), 3)
    ramp_ends = ["2026-02", "2026-04", "2026-06", "2026-09"]
    ramp_starts = ["2025-08-01", "2025-09-01", "2025-10-01", "2025-10-01"]
    for idx, end, start in zip(special[5:], ramp_ends, ramp_starts):  # new-build ramp-up discount
        props[idx]["ramp_up_discount_pct"] = 0.50
        props[idx]["ramp_up_end_period"] = end
        props[idx]["effective_start"] = start
    return props


def effective_rate(prop: dict, period: str) -> float:
    rate = prop["royalty_rate"]
    if prop["ramp_up_end_period"] and period <= prop["ramp_up_end_period"]:
        rate *= (1 - prop["ramp_up_discount_pct"])
    return rate


def fee_base(prop: dict, revenue: float) -> float:
    return revenue * (1 - prop["excluded_revenue_pct"])


def make_crs(prop: dict, period: str, rng: random.Random) -> dict:
    y, m = map(int, period.split("-"))
    days = calendar.monthrange(y, m)[1]
    occ = min(0.95, max(0.30, prop["base_occ"] * SEASON[m] * (1 + rng.gauss(0, 0.02))))
    nights = int(round(prop["rooms"] * days * occ))
    adr = prop["adr"] * (1 + rng.gauss(0, 0.015))
    return {"property_id": prop["property_id"], "period": period,
            "crs_room_revenue": round(nights * adr, 2), "crs_room_nights": nights}


def make_reported(prop: dict, crs: dict, rng: random.Random) -> dict:
    period = crs["period"]
    revenue = round(crs["crs_room_revenue"] * (1 + rng.uniform(-0.012, 0.012)), 2)
    nights = int(round(crs["crs_room_nights"] * (1 + rng.uniform(-0.01, 0.01))))
    due = due_date(period)
    y, m = due.year, due.month
    submitted = date(y, m, rng.randint(3, 15))
    base = fee_base(prop, revenue)
    return {"property_id": prop["property_id"], "period": period,
            "reported_room_revenue": revenue, "reported_room_nights": nights,
            "royalty_paid": round(effective_rate(prop, period) * base, 2),
            "marketing_fee_paid": round(prop["marketing_fee_pct"] * base, 2),
            "submission_date": submitted.isoformat()}


def recompute_fees(prop: dict, rep: dict, rate: float | None = None, mkt: float | None = None) -> None:
    base = fee_base(prop, rep["reported_room_revenue"])
    rate = effective_rate(prop, rep["period"]) if rate is None else rate
    mkt = prop["marketing_fee_pct"] if mkt is None else mkt
    rep["royalty_paid"] = round(rate * base, 2)
    rep["marketing_fee_paid"] = round(mkt * base, 2)


def generate_rows(seed: int = SEED):
    rng = random.Random(seed)
    periods = make_periods()
    props = build_properties(rng)
    by_id = {p["property_id"]: p for p in props}

    crs: dict[tuple, dict] = {}
    rep: dict[tuple, dict] = {}
    for prop in props:
        for per in periods:
            c = make_crs(prop, per, rng)
            crs[(prop["property_id"], per)] = c
            rep[(prop["property_id"], per)] = make_reported(prop, c, rng)

    key_rows: list[dict] = []
    used: dict[str, list[int]] = {}
    normal_pool = [p["property_id"] for p in props
                   if not p["excluded_revenue_pct"] and not p["ramp_up_discount_pct"]]

    def pick(pool, lo=4, hi=11, gap=2):
        for _ in range(1000):
            pid = rng.choice(pool)
            idx = rng.randint(lo, hi)
            if all(abs(idx - j) >= gap for j in used.get(pid, [])):
                used.setdefault(pid, []).append(idx)
                return pid, periods[idx]
        raise RuntimeError("could not place planted row")

    def note(pid, per, ptype, outcome, text):
        key_rows.append({"property_id": pid, "period": per, "plant_type": ptype,
                         "expected_outcome": outcome, "notes": text})

    # ---- Recurring patterns (five franchises held out of the one-off pool) ----
    chronic = rng.sample(normal_pool, 5)
    normal_pool = [p for p in normal_pool if p not in chronic]
    used.update({p: list(range(N_PERIODS)) for p in chronic})  # keep one-off plants off these franchises
    rev_mismatch_fr, rate_fr, late_fr, late2_fr, late3_fr = chronic

    # Chronic revenue mismatch: reported 11-17% below CRS in 4 of the last 6 months (royalty follows reported).
    for idx in (6, 7, 9, 11):
        prop, c, r = by_id[rev_mismatch_fr], crs[(rev_mismatch_fr, periods[idx])], rep[(rev_mismatch_fr, periods[idx])]
        r["reported_room_revenue"] = round(c["crs_room_revenue"] * (1 - rng.uniform(0.11, 0.17)), 2)
        recompute_fees(prop, r)
        note(rev_mismatch_fr, periods[idx], "chronic_revenue_mismatch", "Medium",
             "Recurring: reported revenue 11-17% below CRS in 4 of the last 6 months; royalty consistent with reported.")

    # Recurring royalty-rate mismatch: paid about 1 point under the contract rate in 4 of the last 6 months.
    for idx in (7, 8, 10, 11):
        prop, r = by_id[rate_fr], rep[(rate_fr, periods[idx])]
        recompute_fees(prop, r, rate=prop["royalty_rate"] - rng.uniform(0.008, 0.012))
        note(rate_fr, periods[idx], "recurring_royalty_rate_mismatch", "Medium",
             "Recurring: royalty paid about 1 point below the contract rate in 4 of the last 6 months.")

    # Chronic late submitter: more than 5 days late in 10 of 12 months; marketing fee also short in 3 of them
    # (late + short fee = 5 points, the flag cutoff). Two milder late filers fill out the bottom of the portfolio.
    def make_late(pid: str, idxs: tuple, short_fee: tuple = (), kind: str = "chronic_late_submitter") -> None:
        for idx in idxs:
            per = periods[idx]
            r = rep[(pid, per)]
            r["submission_date"] = (due_date(per) + timedelta(days=rng.randint(8, 24))).isoformat()
            if idx in short_fee:
                recompute_fees(by_id[pid], r, mkt=by_id[pid]["marketing_fee_pct"] - 0.006)
                note(pid, per, kind, "Medium", "Late (8-24 days) and marketing fee about 0.6 point short of contract.")
            else:
                note(pid, per, kind, "Not flagged", "Late (8-24 days) but amounts are correct; late alone is under the cutoff.")

    make_late(late_fr, (0, 1, 3, 4, 6, 7, 8, 9, 10, 11), short_fee=(7, 9, 11))
    make_late(late2_fr, (1, 3, 5, 6, 8, 10), kind="repeat_late_submitter")
    make_late(late3_fr, (2, 5, 8, 10), kind="repeat_late_submitter")

    # ---- High: missing submissions (no franchisee row at all) ----
    for _ in range(2):
        pid, per = pick(normal_pool)
        del rep[(pid, per)]
        note(pid, per, "missing_submission", "High",
             "No franchisee submission for a period past due; CRS shows room activity.")

    # ---- High: under-reported revenue AND royalty paid at a lower rate ----
    for _ in range(1):
        pid, per = pick(normal_pool)
        prop, c, r = by_id[pid], crs[(pid, per)], rep[(pid, per)]
        r["reported_room_revenue"] = round(c["crs_room_revenue"] * (1 - rng.uniform(0.14, 0.24)), 2)
        r["reported_room_nights"] = int(round(c["crs_room_nights"] * (1 - rng.uniform(0.12, 0.20))))
        recompute_fees(prop, r, rate=prop["royalty_rate"] - rng.uniform(0.008, 0.012))
        note(pid, per, "underreport_and_underpay", "High",
             "Reported revenue and nights well below CRS, and royalty paid at a rate below contract.")

    # ---- Medium: royalty does not match contract (one-off causes) ----
    pid, per = pick(normal_pool)
    prop, r = by_id[pid], rep[(pid, per)]
    r["royalty_paid"] = round(prop["royalty_rate"] * r["reported_room_revenue"] * 0.92, 2)
    note(pid, per, "exclusion_not_in_contract", "Medium",
         "Franchisee deducted 8% of revenue as an exclusion that is not in the contract.")

    ramp_props = [p for p in props if p["ramp_up_discount_pct"]]
    ramp_props.sort(key=lambda p: p["ramp_up_end_period"])
    expired = ramp_props[0]
    per = periods[8]
    used.setdefault(expired["property_id"], []).append(8)
    r = rep[(expired["property_id"], per)]
    r["royalty_paid"] = round(expired["royalty_rate"] * 0.5 * fee_base(expired, r["reported_room_revenue"]), 2)
    note(expired["property_id"], per, "ramp_up_discount_expired", "Medium",
         f"Franchisee still taking the 50% ramp-up discount; ramp-up ended {expired['ramp_up_end_period']}.")

    # ---- Medium: spike / drop vs own history (reported tracks CRS, so only history rule fires) ----
    for factor, ptype in ((1.75, "history_spike"), (0.50, "history_drop")):
        pid, per = pick(normal_pool)
        prop = by_id[pid]
        c = crs[(pid, per)]
        c["crs_room_revenue"] = round(c["crs_room_revenue"] * factor, 2)
        c["crs_room_nights"] = int(round(c["crs_room_nights"] * factor))
        old_sub = rep[(pid, per)]["submission_date"]
        rep[(pid, per)] = make_reported(prop, c, rng)
        rep[(pid, per)]["submission_date"] = old_sub
        note(pid, per, ptype, "Medium",
             f"Revenue moved {int(round((factor - 1) * 100)):+d}% vs the property's own prior months in both CRS and reported figures.")

    # ---- Decoys (should NOT be flagged: single low-weight signals) ----
    for _ in range(4):
        pid, per = pick(normal_pool, gap=1)
        r = rep[(pid, per)]
        r["submission_date"] = (due_date(per) + timedelta(days=rng.randint(6, 20))).isoformat()
        note(pid, per, "decoy_late_submission", "Not flagged", "Submitted 6-20 days late; amounts are correct.")

    for _ in range(3):
        pid, per = pick(normal_pool, gap=1)
        prop, c, r = by_id[pid], crs[(pid, per)], rep[(pid, per)]
        r["reported_room_revenue"] = round(c["crs_room_revenue"] * (1 + rng.choice([-1, 1]) * rng.uniform(0.055, 0.085)), 2)
        recompute_fees(prop, r)
        note(pid, per, "decoy_moderate_mismatch", "Not flagged", "Revenue differs from CRS by 5-9%; below the large threshold.")

    pid, per = pick(normal_pool, gap=1)
    prop, c, r = by_id[pid], crs[(pid, per)], rep[(pid, per)]
    r["reported_room_revenue"] = round(c["crs_room_revenue"] * 0.93, 2)
    recompute_fees(prop, r)
    r["submission_date"] = (due_date(per) + timedelta(days=9)).isoformat()
    note(pid, per, "decoy_late_and_moderate_mismatch", "Not flagged",
         "Late by 9 days and revenue 7% below CRS; two low-weight signals still under the cutoff.")

    for _ in range(2):
        pid, per = pick(normal_pool, gap=1)
        prop, r = by_id[pid], rep[(pid, per)]
        recompute_fees(prop, r, mkt=prop["marketing_fee_pct"] - 0.005)
        note(pid, per, "decoy_marketing_fee_short", "Not flagged", "Marketing fee paid 0.5 point below contract; single low-weight signal.")

    for _ in range(2):
        pid, per = pick(normal_pool, gap=1)
        r = rep[(pid, per)]
        r["royalty_paid"] = round(r["royalty_paid"] * (1 + rng.uniform(0.002, 0.006)), 2)
        note(pid, per, "decoy_rounding_difference", "Not flagged", "Royalty within 1% of expected; inside tolerance.")

    # ---- Correct handling of contract terms (true negatives that a naive rule would flag) ----
    excl_props = [p for p in props if p["excluded_revenue_pct"]]
    for p in excl_props[:2]:
        per = rng.choice(periods[2:])
        note(p["property_id"], per, "correct_exclusion_applied", "Not flagged",
             f"Contract excludes {p['excluded_revenue_pct']:.1%} long-stay revenue; royalty correctly computed on net base.")
    for p in ramp_props[1:3]:
        per = periods[3]
        note(p["property_id"], per, "correct_ramp_up_applied", "Not flagged",
             f"50% ramp-up discount in effect through {p['ramp_up_end_period']}; royalty correctly discounted.")

    crs_rows = sorted(crs.values(), key=lambda r: (r["period"], r["property_id"]))
    rep_rows = sorted(rep.values(), key=lambda r: (r["period"], r["property_id"]))
    contract_rows = [{
        "property_id": p["property_id"], "brand_tier": p["brand_tier"],
        "royalty_rate": f"{p['royalty_rate']:.4f}", "marketing_fee_pct": f"{p['marketing_fee_pct']:.4f}",
        "excluded_revenue_category": p["excluded_revenue_category"],
        "excluded_revenue_pct": f"{p['excluded_revenue_pct']:.3f}" if p["excluded_revenue_pct"] else "",
        "ramp_up_discount_pct": f"{p['ramp_up_discount_pct']:.2f}" if p["ramp_up_discount_pct"] else "",
        "ramp_up_end_period": p["ramp_up_end_period"],
        "effective_start": p["effective_start"], "effective_end": p["effective_end"],
    } for p in props]
    order = {"High": 0, "Medium": 1, "Not flagged": 2}
    key_rows.sort(key=lambda k: (order[k["expected_outcome"]], k["plant_type"], k["property_id"], k["period"]))
    return contract_rows, rep_rows, crs_rows, key_rows


def _write(path: Path, fields: list[str], rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def generate(out_dir: Path | None = None, seed: int = SEED) -> dict:
    out_dir = Path(out_dir or ROOT)
    out_dir.mkdir(parents=True, exist_ok=True)
    contract, rep, crs, key = generate_rows(seed)
    paths = {
        "contract": out_dir / "contract_master.csv",
        "reported": out_dir / "franchisee_reported_revenue.csv",
        "crs": out_dir / "crs_revenue.csv",
        "key": out_dir / "planted_answer_key.csv",
    }
    _write(paths["contract"], CONTRACT_FIELDS, contract)
    _write(paths["reported"], REPORTED_FIELDS, rep)
    _write(paths["crs"], CRS_FIELDS, crs)
    _write(paths["key"], KEY_FIELDS, key)
    return {"paths": paths, "contract": contract, "reported": rep, "crs": crs, "key": key}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, default=ROOT)
    parser.add_argument("--seed", type=int, default=SEED)
    args = parser.parse_args(argv)
    res = generate(args.out_dir, args.seed)
    key = res["key"]
    counts: dict[str, int] = {}
    for k in key:
        counts[k["plant_type"]] = counts.get(k["plant_type"], 0) + 1
    print(f"Properties: {len(res['contract'])}  periods: {N_PERIODS}  property-periods (CRS): {len(res['crs'])}")
    print(f"Franchisee submissions: {len(res['reported'])}  (missing: {len(res['crs']) - len(res['reported'])})")
    print("Planted rows by type:")
    for t, n in sorted(counts.items()):
        print(f"  {t:36s} {n}")
    for k, p in res["paths"].items():
        print(f"  wrote {p.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
