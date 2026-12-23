"""Print the evidence totals quoted in the paper from the recorded corpus."""

import json
from itertools import combinations

from lab import PROBES, ROOT, dump, split

rows = json.loads((ROOT / "results/replay.json").read_text())["rows"]


def outcome(r):
    # What a caller could ever tell apart, plus the final count.
    return dump([r["cap"], r["mode"], r["reply"], r["obs"], r["effects"]])


def ambiguity(group, probes):
    mixed = [g for g in split(group, probes) if len({r["effects"] for r in g}) > 1]
    pairs = sum(
        a["effects"] != b["effects"] for g in mixed for a, b in combinations(g, 2)
    )
    return sum(map(len, mixed)), pairs


# A refusal means every seat is taken. No later write can add one.
refusals = [r for r in rows if r["reply"] == "full"]
assert all(r["effects"] == r["obs"]["original"] for r in refusals)
print("refusals settled by the original's row at Q:", len(refusals))
print("distinct outcomes in", len(rows), "combinations:", len(set(map(outcome, rows))))

booked = [
    r for r in rows if (r["cap"], r["mode"], r["reply"]) == (2, "fresh", "booked")
]
distinct = list({outcome(r): r for r in booked}.values())
print("\nfresh key, two seats, booked: orders and pairs, then distinct outcomes")
for probes in [
    [],
    ["F"],
    ["owner"],
    ["original"],
    ["key"],
    PROBES[:5],
    ["settledOwner"],
    ["settledOwner", "settledOther"],
    ["settledOriginal"],
]:
    print(
        "+".join(probes) or "none", *ambiguity(booked, probes), *ambiguity(distinct, probes)
    )
