"""Count unordered pairs with equal readings and unequal outcomes."""

import json
from itertools import combinations

from lab import PROBES, ROOT, split

data = json.loads((ROOT / "results/replay.json").read_text())
rows = [
    r
    for r in data["rows"]
    if r["cap"] == 2 and r["mode"] == "fresh" and r["reply"] == "booked"
]
for mask in [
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
    groups = split(rows, mask)
    mixed = [g for g in groups if len({r["effects"] for r in g}) > 1]
    clashes = sum(
        a["effects"] != b["effects"] for g in mixed for a, b in combinations(g, 2)
    )
    print("+".join(mask) or "base", len(groups), sum(map(len, mixed)), clashes)
