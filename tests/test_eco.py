import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

from rcc_manager.eco import review, validate


CASE = Path(__file__).resolve().parents[1] / "examples" / "clock_lane"


class LayoutReviewTests(unittest.TestCase):
    def evaluate(self, name):
        return review(CASE / "before.dspf", CASE / "brief.json", CASE / f"{name}.dspf", top=3)

    def test_same_size_capacitors_have_different_receiver_effects(self):
        r = self.evaluate("balanced")
        caps = [x for x in r["experiments"] if x["kind"] == "C"]
        self.assertEqual(len({x["original_si"] for x in caps}), 1)
        self.assertEqual(caps[0]["evidence"]["element"], "C_PK3")
        self.assertLess(caps[0]["delta"]["peak_mV"], caps[-1]["delta"]["peak_mV"])
        self.assertTrue(r["revision"]["all_within_budget"])
        self.assertAlmostEqual(r["baseline"]["metrics"]["path_ohm"], 14.24)
        self.assertAlmostEqual(r["revision"]["metrics"]["path_ohm"], 8.24)
        priorities = {p["metric"]: p for p in r["priorities"]}
        self.assertEqual(priorities["path_ohm"]["element"], "R_PV")
        self.assertIn("peak_mV", priorities["path_ohm"]["other_budget_increases"])

    def test_overcorrection_fails_matching_even_with_lower_victim_noise(self):
        r = self.evaluate("overcorrected")["revision"]
        self.assertEqual(r["checks"]["peak_mV"]["status"], "pass")
        self.assertEqual(r["checks"]["clock_cc_delta_fF"]["status"], "fail")
        self.assertFalse(r["all_within_budget"])

    def test_revision_without_direct_coupling_and_without_budgets(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            text = (CASE / "before.dspf").read_text()
            (root / "removed.dspf").write_text(
                "\n".join(l for l in text.splitlines() if not l.startswith("C_PK"))
            )
            brief = json.loads((CASE / "brief.json").read_text())
            brief["limits"] = {}
            (root / "brief.json").write_text(json.dumps(brief))
            r = review(CASE / "before.dspf", root / "brief.json", root / "removed.dspf", top=1)
            self.assertEqual(r["revision"]["metrics"]["peak_mV"], 0)
            self.assertIsNone(r["revision"]["all_within_budget"])

    def test_invalid_constraints(self):
        spec = json.loads((CASE / "brief.json").read_text())
        for key, value in (("drive_ohm", False), ("limits", {"peak_mV": float("nan")}), ("matched", None)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate(dict(spec, **{key: value}))

    @unittest.skipUnless(importlib.util.find_spec("klayout"), "requires optional KLayout package")
    def test_geometry_and_html_match_the_drawn_shapes(self):
        from rcc_manager.eco_layout import attach_geometry
        from rcc_manager.eco_report import page

        r = self.evaluate("balanced")
        attach_geometry(r, CASE / "before.gds", "clock_lane", CASE / "layers.json", "um")
        evidence = {x["evidence"]["element"]: x["layout"] for x in r["experiments"]}
        self.assertEqual(evidence["C_PK3"]["edge_gap_um"], 0.5)
        self.assertEqual(evidence["C_PK3"]["facing_edge_length_um"], 48)
        self.assertEqual(evidence["R_PV"]["landing_cuts"], 1)
        self.assertIn("Drawn landing: 1 cut", page(r))
