import base64
import json
from pathlib import Path

base = Path(__file__).resolve().parents[1]
(base / "docs").mkdir(exist_ok=True)
template = (base / "src/template.html").read_text()
for name, font in (("__SANS__", "geist"), ("__MONO__", "geist-mono")):
    raw = (base / f"src/fonts/{font}.woff2").read_bytes()
    template = template.replace(name, base64.b64encode(raw).decode())
challenge = json.loads((base / "results/challenge.json").read_text())[0]["rows"]
template = template.replace(
    "__CHALLENGE__", json.dumps(challenge).replace("<", r"\u003c")
)
transfer = json.loads((base / "results/adapter.json").read_text())
cases = transfer["runs"]["SQLite"]["rows"]
assert len(cases) == 32 and cases == transfer["runs"]["DuckDB"]["rows"]
template = template.replace(
    "__ADAPTER__", json.dumps(cases, separators=(",", ":")).replace("<", r"\u003c")
)
crash = json.loads((base / "results/crash.json").read_text())
assert len(crash["rows"]) == 48
template = template.replace(
    "__CRASH__", json.dumps(crash, separators=(",", ":")).replace("<", r"\u003c")
)
data = json.loads((base / "results/replay.json").read_text())
assert len(data["rows"]) == 1930
assert {e["engine"] for e in data["audit"]} == {"DuckDB", "SQLite"}
(base / "docs" / "index.html").write_text(
    template.replace(
        "__REPLACE__", json.dumps(data, separators=(",", ":")).replace("<", r"\u003c")
    )
)
