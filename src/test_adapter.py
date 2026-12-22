"""Check every adapter result against a separate closed-form prediction."""

import json
from pathlib import Path
from unittest import TestCase, main

from adapter import run


class BoundaryTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = run()
        cls.rows = cls.result["runs"]["SQLite"]["rows"]

    def test_repeat(self):
        saved = json.loads(
            (Path(__file__).resolve().parents[1] / "results/adapter.json").read_text()
        )
        self.assertEqual(self.result["powertools"], saved["powertools"])
        for engine in ("SQLite", "DuckDB"):
            self.assertEqual(
                self.result["runs"][engine]["rows"], saved["runs"][engine]["rows"]
            )

    def test_contract(self):
        self.assertEqual(
            len({(r["cap"], r["guard"], r["fault"], r["rival"]) for r in self.rows}), 32
        )
        for r in self.rows:
            initial = int(r["fault"] in ("after_commit", "after_return"))
            cached = r["fault"] == "after_return"
            already = cached or (r["guard"] and initial)
            space = r["cap"] > initial + int(r["rival"])
            self.assertEqual(r["reply"], "booked" if already or space else "full")
            self.assertEqual(r["effects"], initial + int(space and not already))
            self.assertEqual(
                r["store"],
                ["start", "complete", "hit"]
                if cached
                else ["start", "delete", "start", "complete"],
            )

    def test_same_transcript(self):
        rows = [
            r for r in self.rows if r["cap"] == 2 and not r["guard"] and not r["rival"]
        ]
        self.assertEqual({r["reply"] for r in rows}, {"booked"})
        self.assertEqual([r["effects"] for r in rows], [1, 1, 2, 1])

    def test_capacity(self):
        for guard in (False, True):
            rows = [
                r
                for r in self.rows
                if r["guard"] == guard and r["fault"] == "after_commit"
            ]
            self.assertEqual(sum(r["effects"] == 2 for r in rows), int(not guard))
            self.assertEqual(
                sum(r["reply"] == "full" and r["effects"] == 1 for r in rows),
                0 if guard else 3,
            )


if __name__ == "__main__":
    main()
