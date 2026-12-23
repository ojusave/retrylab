"""Check the recorded SpacetimeDB runs against a separate prediction. Needs no server."""

import json
from pathlib import Path
from unittest import TestCase, main

SAVED = Path(__file__).resolve().parents[1] / "results/spacetimedb.json"
COMMITTED = ("reply lost", "client killed after commit", "server killed after commit")
LATE = ("client killed, request arrives late", "client paused, request arrives late")


def predict(fault, design, cap):
    remembers = design in ("key 60 s", "intent")
    if fault == "ten calls at once":  # all ten arrive before the 500 ms key expires
        if design == "none":
            return {"reply": "mixed", "seats": cap}
        return {"reply": "booked", "seats": 1}
    arrivals = ["retry"]
    if fault in COMMITTED:
        arrivals = ["first", "retry"]
    elif fault in LATE:
        arrivals = ["retry", "first"]
    rows, reply = [], {}
    for attempt in arrivals:
        if rows and remembers:
            reply[attempt] = "booked"
        elif len(rows) < cap:
            rows.append(attempt)
            reply[attempt] = "booked"
        else:
            reply[attempt] = "full"
    return {"reply": reply["retry"], "seats": len(rows), "booked_by": sorted(rows)}


class SpacetimeTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.saved = json.loads(SAVED.read_text())
        cls.n = cls.saved["repeats"]

    def test_every_case(self):
        cases = self.saved["booking"]
        self.assertEqual(len({(c["fault"], c["design"], c["cap"]) for c in cases}), 56)
        self.assertEqual(len(cases), 56)
        for c in cases:
            want = predict(c["fault"], c["design"], c["cap"]) | {"runs": self.n}
            self.assertEqual(c["seen"], [want], c)

    def test_totals_in_the_paper(self):
        def runs(design, seats):
            seen = [s for c in self.saved["booking"] if c["design"] == design for s in c["seen"]]
            return sum(s["runs"] for s in seen if s["seats"] == seats), sum(s["runs"] for s in seen)

        self.assertEqual(self.n, 20)
        self.assertEqual(runs("none", 2), (120, 280))
        self.assertEqual(runs("key 500 ms", 2), (100, 280))
        self.assertEqual(runs("key 60 s", 1), (280, 280))
        self.assertEqual(runs("intent", 1), (280, 280))

    def test_crashes_and_payment(self):
        self.assertEqual(self.saved["crash_inside_call"], [{"status": 530, "seats": 0, "runs": self.n}])
        # The default reply waits until the booking is durable. Opting out can lose it.
        seen = self.saved["killed_after_yes_confirmed_true"]
        self.assertEqual(seen, [{"status": 200, "seats": 1, "runs": 10 * self.n}])
        seen = self.saved["killed_after_yes_confirmed_false"]
        self.assertEqual(sum(s["runs"] for s in seen), 10 * self.n)
        self.assertEqual({s["seats"] for s in seen}, {0, 1})
        self.assertEqual(len(self.saved["payment"]), 4)
        for c in self.saved["payment"]:
            charges = 1 if c["bank_checks_order"] else 2
            want = {"reply": '200 "booked"', "seats": 1, "charges": charges, "runs": self.n}
            self.assertEqual(c["seen"], [want], c)


if __name__ == "__main__":
    main()
