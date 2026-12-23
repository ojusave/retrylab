"""Check the recorded crash runs against a separate prediction. Needs no emulator."""

import json
from pathlib import Path
from unittest import TestCase, main

SAVED = Path(__file__).resolve().parents[1] / "results/crash.json"


def predict(r):
    fault, cap, guard, after = r["fault"], r["cap"], r["guard"], r["retry"] == "after"
    committed = fault in ("reply_lost", "exception_after_commit", "kill_after_commit")
    before = {"reply_lost": "COMPLETED", "exception_after_commit": "deleted"}.get(
        fault, "INPROGRESS"
    )
    seats = int(committed)
    if before == "COMPLETED":
        reply, record, calls = "booked", "COMPLETED", 1
    elif before == "INPROGRESS" and not after:
        reply, record, calls = "in_progress", "INPROGRESS", 1
    else:
        record, calls = "COMPLETED", 2
        found = guard and seats
        reply = "booked" if found or seats < cap else "full"
        seats += int(reply == "booked" and not found)
    seen = seats
    if fault in ("kill_in_flight", "pause_before_sql"):  # the first write lands last
        seats += int(seats < cap and not (guard and seats))
    return {
        "before": before,
        "reply": reply,
        "record": record,
        "seen": seen,
        "original": int(committed),
        "effects": seats,
        "calls": calls,
    }


class CrashTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = json.loads(SAVED.read_text())["rows"]

    def pick(self, **want):
        return [r for r in self.rows if all(r[k] == v for k, v in want.items())]

    def test_every_case(self):
        keys = {(r["cap"], r["guard"], r["fault"], r["retry"]) for r in self.rows}
        self.assertEqual(len(keys), len(self.rows))
        self.assertEqual(len(keys), 48)
        for r in self.rows:
            self.assertEqual({k: r[k] for k in predict(r)}, predict(r), r)

    def test_same_evidence_different_outcome(self):
        rows = self.pick(cap=2, guard=False, retry="after", reply="booked", seen=1)
        rows = [r for r in rows if not r["original"]]
        self.assertEqual({r["record"] for r in rows}, {"COMPLETED"})
        self.assertEqual({r["before"] for r in rows}, {"INPROGRESS"})
        self.assertEqual(sorted(r["effects"] for r in rows), [1, 2, 2])

    def test_guard(self):
        guarded, plain = self.pick(guard=True), self.pick(guard=False)
        self.assertEqual(max(r["effects"] for r in guarded), 1)
        self.assertFalse([r for r in guarded if r["reply"] == "full"])
        self.assertEqual(sum(r["effects"] == 2 for r in plain), 5)


if __name__ == "__main__":
    main()
