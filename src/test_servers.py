"""Check the recorded PostgreSQL and MariaDB runs against a separate prediction. Needs no server."""

import json
from pathlib import Path
from unittest import TestCase, main

from test_spacetime import predict

SAVED = Path(__file__).resolve().parents[1] / "results/servers.json"
# With one retry at a time, every rule that remembers the order behaves like the intent check.
SAME_AS = {"none": "none", "key 500 ms": "key 500 ms", "key 60 s": "key 60 s"}
RULES = {"none", "key 500 ms", "key 60 s", "look", "look, serializable", "unique", "unique, lock"}


class ServerTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.saved = json.loads(SAVED.read_text())

    def test_one_retry(self):
        self.assertEqual(set(self.saved), {"PostgreSQL", "MariaDB"})
        for name, db in self.saved.items():
            self.assertEqual(db["repeats"], 20)
            cases = {(c["fault"], c["design"], c["cap"]): c["seen"] for c in db["booking"]}
            self.assertEqual(len(cases), 7 * len(RULES) * 2)
            for (fault, design, cap), seen in cases.items():
                if fault != "ten calls at once":
                    want = predict(fault, SAME_AS.get(design, "intent"), cap) | {"runs": 20}
                    self.assertEqual(seen, [want], (name, fault, design, cap))

    def test_ten_calls_at_once(self):
        # Interleavings vary from run to run. What each rule guarantees does not.
        for name, db in self.saved.items():
            for c in db["booking"]:
                if c["fault"] != "ten calls at once":
                    continue
                where = (name, c["design"], c["cap"])
                self.assertEqual(sum(s["runs"] for s in c["seen"]), 200, where)
                extra = any(s["seats"] > 1 for s in c["seen"])
                self.assertEqual(extra, c["design"] in ("none", "look"), where)
                if c["design"] in ("look, serializable", "unique, lock") or c["design"].startswith("key"):
                    self.assertEqual(c["seen"], [{"seats": 1, "told_full": False, "runs": 200}], where)

    def test_postgres_commit_status(self):
        said = {
            "server killed after commit": (["committed", 1], ["committed", 1]),
            "COMMIT arrives late": (["in progress", 0], ["committed", 1]),
            "server killed before COMMIT, after another customer commits": (["aborted", 0], ["aborted", 0]),
            # The ID was reused, so the last answer is about somebody else's transaction.
            "server killed before COMMIT": (["error: in the future", 0], ["committed", 0]),
        }
        for when, (early, final) in said.items():
            seen = self.saved["PostgreSQL"]["status"][when]
            self.assertEqual(seen, [{"at_inspection": early, "final": final, "runs": 20}], when)


if __name__ == "__main__":
    main()
