import io
import json
import math
from pathlib import Path
import tempfile
import unittest

from rcc_manager.clock_probe import probe
from rcc_manager.diagnose import add_edge_scenario, load_inventory, screen
from rcc_manager.dspf import parse


class ClockDiagnosisTests(unittest.TestCase):
    def test_clock_fraction_and_differential_on_real_elements(self):
        path = Path(__file__).resolve().parents[1] / "examples/input_pair.dspf"
        profile = {"differential_pairs": [["INP", "INN"]]}
        result = screen(*load_inventory(path), profile, 0.25, 2, 5, 10)
        first = result["by_fraction"][0]
        self.assertEqual((first["victim"], first["clock"]), ("INP", "CLK"))
        self.assertAlmostEqual(first["cc_fF"], 15)
        self.assertAlmostEqual(first["share_pct"], 1500 / 27)
        self.assertEqual(first["evidence"]["line"], 14)
        self.assertAlmostEqual(result["differential"][0]["by_asymmetry"][0]["delta_fF"], 12)

    def test_rails_and_unknowns_do_not_displace_named_victims(self):
        names = ("VDDCLK", "CLK", "CLKSEL", "X1/25", "IN")
        pairs = {tuple(sorted(("CLK", n))): v for n, v in zip(names, (100, 0, 15, 3, 1)) if n != "CLK"}
        metrics = {
            n: {"ground_fF": 4, "coupling_fF": sum(v for k, v in pairs.items() if n in k)} for n in names
        }
        result = screen("test", metrics, pairs, {}, {}, 0.25, 2, 5, 1)
        self.assertEqual(result["clocks"], ["CLK"])
        self.assertEqual(result["by_fraction"][0]["victim"], "IN")
        self.assertEqual(result["anonymous_by_fraction"][0]["victim"], "X1/25")
        with self.assertRaisesRegex(ValueError, "conflicting"):
            screen("test", metrics, pairs, {}, {"rails": ["CLK"], "clocks": ["CLK"]}, 0.25, 2, 5, 1)

    def test_truncated_inventory_is_rejected(self):
        data = dict(
            schema="rcc.coupling-inventory.v1", nets={"a": {"ground_fF": 0, "coupling_fF": 2}}, pairs=[]
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "index.json"
            path.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "incomplete"):
                load_inventory(path)

    def test_phase_peer_comparison_includes_uncoupled_clocks(self):
        clocks = [f"CLK<{i}>" for i in range(4)]
        values = [6, 1, 2, 0]
        pairs = {(n, "OUT"): v for n, v in zip(clocks, values) if v}
        metrics = {n: dict(ground_fF=1, coupling_fF=v) for n, v in zip(clocks, values)}
        metrics["OUT"] = dict(ground_fF=1, coupling_fF=sum(values))
        r = screen("demo", metrics, pairs, {}, {"clocks": clocks}, 0.25, 2, 5, 5)
        self.assertEqual(
            r["by_fraction"][0]["clock_bus_peers"],
            dict(other_clocks=3, coupled_peers=2, median_fF=1, ratio=6),
        )

    def test_distributed_probe_matches_one_pole_and_preserves_loading(self):
        c = parse(io.StringIO("*|NET A 0\nC1 A CK 6f\nC2 A CK 4f\nC3 A 0 10f\n*|NET CK 0\n"))
        report = probe(c, "CK", "A", "A", ["A"], 1, 20, [1000], 1)
        row = report["drive_cases"][0]
        expected = 500 * (1 - math.exp(-1))
        self.assertAlmostEqual(row["peak_mV"], expected, delta=0.6)
        self.assertAlmostEqual(row["remaining_peak_mV"] / row["peak_mV"], 0.4)
        self.assertLess(row["step_refinement_max_delta_mV"], 0.6)
        screen_result = {
            "by_fraction": [dict(cc_fF=10, load_fF=20)],
            "by_capacitance": [],
            "anonymous_by_fraction": [],
        }
        add_edge_scenario(screen_result, 1, 20, [1000], 0)
        self.assertAlmostEqual(screen_result["by_fraction"][0]["scenario_peaks"][0]["peak_mV"], expected)
