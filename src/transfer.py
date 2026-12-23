"""Freeze decision tables on the original orders. Test every order containing T."""

import json
from collections import Counter, defaultdict
from itertools import combinations, permutations

from lab import PROBES, ROOT, connect, execute


def orders():
    # T is mandatory, O, P and S optional. L precedes R precedes Q.
    for n in range(4):
        for extra in combinations("OPS", n):
            for seq in permutations("LRQT" + "".join(extra)):
                if seq.index("L") < seq.index("R") < seq.index("Q"):
                    yield "".join(seq)


def predict(table, events):
    # In the two-seat fresh-key case all keys are distinct. The first
    # two attempts in order commit seats. L and Q never attempt a write.
    for r in events:
        writes = [e for e in r["seq"] if e in "ROPST"][:2]
        assert [a[1] for a in r["rows"]] == writes
        assert (r["reply"] == "booked") == ("R" in writes)
        assert r["effects"] == sum(e in "OR" for e in writes)
    results = {}
    for label, probes in {
        "five_early": PROBES[:5],
        "account_and_S": ["settledOwner", "settledOther"],
        "original": ["settledOriginal"],
    }.items():

        def key(r, probes=probes):
            return tuple(r["obs"][k] for k in probes)

        bins = defaultdict(set)
        for r in table:
            bins[key(r)].add(r["effects"])
        fixed = {k: next(iter(v)) for k, v in bins.items() if len(v) == 1}
        totals = Counter()
        first = None
        for r in events:
            if r["reply"] != "booked":
                continue
            guess = fixed.get(key(r))
            if guess is None:
                totals["defer_seen" if key(r) in bins else "defer_unseen"] += 1
            elif guess == r["effects"]:
                totals["correct"] += 1
            else:
                totals["wrong"] += 1
                if first is None:
                    first = {
                        "sequence": r["seq"],
                        "predicted": guess,
                        "actual": r["effects"],
                        "reading": list(key(r)),
                    }
        results[label] = {"scores": dict(totals), "first_error": first}
    return results


def late_deletion(events):
    # Two repairs for a receipt deleted after Q, scored with T in every order.
    rows = [r for r in events if r["reply"] == "booked"]
    totals = Counter()
    for r in rows:
        o = r["obs"]
        by_count = o["settledOwner"] - o["settledOther"]
        by_attempt = 1 + o["settledOriginal"] - o["original"]
        has_t = any(row[1] == "T" for row in r["rows"])
        assert (by_count != r["effects"]) == has_t
        totals["count_wrong"] += by_count != r["effects"]
        totals["attempt_wrong"] += by_attempt != r["effects"]
    return {"successful": len(rows), **totals}


def main():
    base = json.loads((ROOT / "results/replay.json").read_text())
    train = [
        r
        for r in base["rows"]
        if (r["cap"], r["mode"], r["reply"]) == (2, "fresh", "booked")
    ]
    sequences = list(orders())
    assert len(train) == 115 and len(set(sequences)) == len(sequences) == 1264
    assert all("T" not in r["seq"] for r in train)
    data = {}
    for engine in ("SQLite", "DuckDB"):
        with connect(engine) as (db, reader, version):
            events = {
                mode: [execute(db, reader, engine, 2, mode, seq) for seq in sequences]
                for mode in ("fresh", "late")
            }
            data[engine] = events
            print(engine, version, len(sequences), flush=True)
    assert data["SQLite"] == data["DuckDB"]
    rows = data["SQLite"]["fresh"]
    result = {
        "orders": len(rows),
        "successful": sum(r["reply"] == "booked" for r in rows),
        "rules": predict(train, rows),
        "late_deletion": late_deletion(data["SQLite"]["late"]),
    }
    print(json.dumps(result, indent=2))
    (ROOT / "local-transfer.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
