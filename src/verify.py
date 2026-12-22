"""Check locally regenerated data against the recorded demo corpus."""

import json
from pathlib import Path

root = Path(__file__).resolve().parents[1]


def normalized(obj):
    if isinstance(obj, dict):
        return {key: normalized(v) for key, v in obj.items() if key != "version"}
    if isinstance(obj, list):
        return list(map(normalized, obj))
    return obj


for name, stored in [
    ("main", "replay"),
    ("challenge", "challenge"),
    ("adapter", "adapter"),
    ("transfer", "transfer"),
]:
    source = json.loads((root / f"local-{name}.json").read_text())
    target = json.loads((root / f"results/{stored}.json").read_text())
    if normalized(source) != normalized(target):
        raise SystemExit(f"{name} differs from the recorded data")
    print(f"{name} matched")
