"""Cross-check transfer totals by insertion into the old orders and prefix counting."""

import json
from collections import Counter
from unittest import TestCase

from lab import ROOT
from transfer import orders


class TransferTests(TestCase):
    @classmethod
    def setUpClass(cls):
        original = json.loads((ROOT / "results/replay.json").read_text())["rows"]
        cls.seq = {
            r["seq"][:i] + "T" + r["seq"][i:]
            for r in original
            if r["mode"] == "fresh" and r["cap"] == 2
            for i in range(len(r["seq"]) + 1)
        }
        cls.report = json.loads((ROOT / "results/transfer.json").read_text())

    def test_insertion(self):
        self.assertEqual(self.seq, set(orders()))
        self.assertEqual(self.report["orders"], len(self.seq))

    def test_first_two(self):
        # A new key is issued for R. Every write competes for the same two seats.
        counts = Counter()
        for seq in self.seq:
            winners = seq.replace("L", "").replace("Q", "")[:2]
            if "R" not in winners:
                continue
            counts["booked"] += 1
            counts["T wins"] += int("T" in winners)
            self.assertEqual(
                winners.count("O") + 1, len([e for e in winners if e in "OR"])
            )
        scores = self.report["rules"]
        self.assertEqual(counts["booked"], 538)
        self.assertEqual(counts["T wins"], 163)
        self.assertEqual(self.report["successful"], counts["booked"])
        self.assertEqual(
            scores["account_and_S"]["scores"],
            {"wrong": counts["T wins"], "correct": counts["booked"] - counts["T wins"]},
        )
        self.assertEqual(scores["original"]["scores"], {"correct": 538})
        self.assertEqual(
            scores["five_early"]["scores"],
            {"correct": 273, "defer_seen": 118, "defer_unseen": 147},
        )
        self.assertEqual(scores["account_and_S"]["first_error"]["sequence"], "LRQT")

    def test_late_deletion(self):
        # R and an O before Q share K. After Q the receipt is gone and O can insert.
        booked = wrong = 0
        for seq in self.seq:
            seats, k_saved = [], None
            for e in seq:
                if e == "Q":
                    k_saved = None
                elif e in "OR":
                    if k_saved is None:
                        k_saved = len(seats) < 2
                        if k_saved:
                            seats.append(e)
                    if e == "R":
                        reply = k_saved
                elif e != "L" and len(seats) < 2:
                    seats.append(e)
            booked += reply
            wrong += reply and "T" in seats
        self.assertEqual(
            self.report["late_deletion"],
            {"successful": booked, "count_wrong": wrong, "attempt_wrong": 0},
        )
