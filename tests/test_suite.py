import io
import math
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from rcc_manager import analysis, matching, quality
from rcc_manager.cli import main
from rcc_manager.dspf import parse, read
from rcc_manager.report import html_page
from rcc_manager.response import response

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def circuit(text):
    return parse(io.StringIO(text))


class ResponseTest(unittest.TestCase):
    def test_known_rc_pole_and_crossings(self):
        c = circuit("*|NET A 1p\nR1 A mid 900\nR2 mid B 0\nC1 B 0 .25p\nC2 B 0 .75p")
        r = response(c, "A", ["B"], 100, [1 / (2 * math.pi * 1e-9)], 4000, 1000)
        ac = r["tables"]["AC transfer"][0]
        self.assertAlmostEqual(ac["gain_V_per_V"], 1 / math.sqrt(2))
        self.assertAlmostEqual(ac["phase_deg"], -45)
        step = r["tables"]["Step timing"][0]
        self.assertAlmostEqual(step["first_moment_ps"], 1000)
        for pct in (10, 50, 90):
            self.assertAlmostEqual(step[f"t{pct}_ps"], -1000 * math.log(1 - pct / 100), delta=2.5)
        self.assertLess(step["t50_refinement_delta_ps"], 1)
        self.assertIn("Step propagation", html_page([r]))
        short = response(c, "A", ["B"], 100, stop_ps=5)
        self.assertIsNone(short["tables"]["Step timing"][0]["t50_ps"])

    def test_coupled_highpass_and_instantaneous_peak(self):
        c = circuit("*|NET A 1p\nC1 A B 1p\n*|NET B 1p")
        with self.assertRaisesRegex(ValueError, "floating"):
            response(c, "A", ["B"], 1000, [1e8])
        r = response(c, "A", ["B"], 1000, [1 / (2 * math.pi * 2e-9)], 5000, 1000, [("B", 1000)])
        ac = r["tables"]["AC transfer"][0]
        self.assertAlmostEqual(ac["gain_V_per_V"], 0.5 / math.sqrt(2))
        self.assertAlmostEqual(ac["phase_deg"], 45)
        step = r["tables"]["Step timing"][0]
        self.assertAlmostEqual(step["peak_abs_V"], 0.5)
        self.assertIsNone(step["t50_ps"])
        self.assertAlmostEqual(r["tables"]["Waveform"][0]["voltage_V"], 0.5)

    def test_no_cap_has_instant_step(self):
        c = circuit("*|NET S\nR1 S X 10")
        row = response(c, "S", ["X"], 10, stop_ps=3)["tables"]["Step timing"][0]
        self.assertEqual(row["t50_ps"], 0)
        self.assertEqual(row["first_moment_ps"], 0)


class InspectionTest(unittest.TestCase):
    def test_strapped_contacts_and_layer_power(self):
        c = read(EXAMPLES / "parasitic_review/contacts.dspf")
        r = matching.group_resistance(c, ["S1", "S2"], ["D"], 1)
        self.assertAlmostEqual(r["metrics"]["effective_ohm"], 20 / 3)
        rows = r["tables"]["Path contribution by layer"]
        self.assertAlmostEqual(rows[0]["contribution_ohm"], 40 / 9)
        self.assertAlmostEqual(sum(row["contribution_ohm"] for row in rows), 20 / 3)
        with self.assertRaises(ValueError):
            matching.group_resistance(c, ["D"], ["D"])

    def test_pair_budget_mapping_and_missing_evidence(self):
        c = read(EXAMPLES / "layer_pair.dspf")
        r = analysis.coupling_budget(c, "B", "A", 1)
        self.assertEqual(r["tables"]["Coupling budget"][0]["layer_pair"], "M1/M2")
        self.assertAlmostEqual(r["metrics"]["total_fF"], 12)
        c = read(EXAMPLES / "input_pair.dspf")
        r = analysis.coupling_budget(c, "INP", None, 1)
        self.assertAlmostEqual(r["metrics"]["unannotated_fF"], 17)
        self.assertEqual(r["metrics"]["groups"], 2)
        self.assertEqual(r["tables"]["Coupling budget"][0]["line"], 14)

    def test_pin_loads_access_and_distributed_timing(self):
        c = read(EXAMPLES / "input_pair.dspf")
        r = matching.device_match(c, "M1", "M2", drive_ohm=100, stop_ps=100, trials=4)
        pin = r["tables"]["Pin comparisons"][0]
        self.assertAlmostEqual(pin["left_path_ohm"], 15)
        self.assertAlmostEqual(pin["delta_path_ohm"], 0)
        self.assertAlmostEqual(pin["delta_pin_external_fF"], 0)
        self.assertGreater(pin["delta_t50_ps"], 0.5)
        changes = r["tables"]["Pin skew capacitor trials"]
        self.assertEqual(changes[0]["element"], "C_PK1")
        self.assertGreater(changes[0]["improvement_ps"], 0.3)
        self.assertTrue(any(trial["improvement_ps"] < 0 for trial in changes))
        self.assertIn("Inspect C_PK1 at DSPF line 14", html_page([r]))
        self.assertIn("Slowest t50 (ps)", html_page([r]))
        self.assertEqual(
            {p["role"] for p in r["tables"]["Direct pin coupling by partner"]},
            {"external", "matched counterpart"},
        )
        c.pins["CLK:1"] = ("M2", "D", 26)
        c.ports["INP:via"] = 7
        r = matching.device_match(c, "M1", "M2")
        rows = {v["pin"]: v for v in r["tables"]["Pin comparisons"]}
        self.assertIsNone(rows["G"]["left_path_ohm"])
        self.assertEqual(rows["D"]["status"], "missing_left")
        r = matching.device_match(c, "M1", "M2", {"INP": "INP"})
        self.assertEqual(r["tables"]["Pin comparisons"][1]["left_path_status"], "solved")

    def test_audit_parallel_edges_bridges_islands_and_headers(self):
        raw = "*|NET N 1f\n*|P (a I 0) (b O 0) (d O 0)\nR1 a b 10\nR2 a b 12\nR3 b d 3\nR4 u v 5\nC1 b 0 2f\n*|NET E bad"
        c = circuit(raw)
        r = quality.audit(c)
        self.assertEqual(
            {x["rule"] for x in r["tables"]["QA findings"]},
            {"header_cap_mismatch", "multiple_resistive_islands", "empty_section", "unreadable_header_cap"},
        )
        bridges = r["tables"]["Single resistor cuts between terminals"]
        self.assertEqual([b["line"] for b in bridges], [5])
        self.assertEqual(r["metrics"]["components"], 2)
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "sample.dspf"
            src.write_text(raw)
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(main(["audit", str(src), "--fail-on-findings", "--json"]), 1)

    def test_revision_element_identity_context_and_ranking(self):
        before = circuit("*|VENDOR old\n*|NET A\nR1 A X 10\nR2 A X 4\nC1 X B 2f\n*|NET B\n*|NET D")
        after = circuit("*|VENDOR new\n*|NET A\nR1 X A 10\nR2 A X 5\nC1 A B 2f\nC2 A B 1f\n*|NET B")
        r = quality.revision(before, after, 1, {"corner": "tt"}, {"corner": "ff"})
        m = r["metrics"]
        self.assertEqual(
            (m["changed_R_records"], m["changed_C_records"], m["context_differences"]), (1, 2, 2)
        )
        self.assertEqual(m["changed_net_inventories"], 3)
        self.assertEqual(m["nets_with_changed_elements"], 2)
        self.assertAlmostEqual(r["tables"]["Coupling changes"][0]["delta_fF"], 1)
        r = quality.revision(before, after)
        self.assertEqual({c["status"] for c in r["tables"]["C changes (fF)"]}, {"added", "rewired"})
        self.assertEqual(r["tables"]["R changes (ohm)"][0]["element"], "R2")

    def test_declared_cap_header_conventions(self):
        c = circuit("*|NET A 2f\nC1 A B 4f\n*|NET B 2f")
        self.assertEqual(quality.audit(c, cc_share=0.5)["metrics"]["findings"], 0)
        self.assertEqual(quality.audit(c)["metrics"]["findings"], 2)
