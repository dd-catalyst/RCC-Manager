import gzip
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from rcc_manager import analysis
from rcc_manager.dspf import magnitude, parse, read
from rcc_manager.report import html_page


ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "examples/input_pair.dspf"


def fragment(body):
    return parse(io.StringIO("*|NET A 0\n" + body))


class ParserTests(unittest.TestCase):
    def test_wrapped_dspf_metadata(self):
        c = fragment("*|I (M1:G M1 G I 0 -1.25\n*+ 3.75)\nR1 A M1:G 3\n")
        self.assertEqual(c.coords["M1:G"], ("-1.25", "3.75"))
        self.assertEqual(c.resistors[0].line, 4)

    def test_units_and_continuation(self):
        c = fragment("R1 A t\n+ 2megohm\nC1 t 0 1.2e-3pF\n")
        self.assertEqual(c.resistors[0].value, 2e6)
        self.assertEqual(c.resistors[0].line, 2)
        self.assertAlmostEqual(c.capacitors[0].value / 1e-15, 1.2)
        self.assertEqual(magnitude("2M", "R", 1), .002)

    def test_malformed_values(self):
        for token in ("NaN", "-1p", "1e999", "3kohmsx", "{CVAR}"):
            with self.subTest(token=token), self.assertRaisesRegex(ValueError, "line 2"):
                fragment(f"C1 A 0 {token}")

    def test_ambiguous_input_fails_loudly(self):
        for body in ("C1 A missing 1p", "R1 A n 2 m=3", "R1 A n 2\nr1 A n 2",
                     "R1 A n 2\n*|NET B 0\nR2 B n 1", ".SUBCKT another x y",
                     ".include other.dspf", "L1 A 0 1n"):
            with self.subTest(body=body), self.assertRaisesRegex(ValueError, "line"):
                fragment(body)

    def test_instance_section_excludes_intentional_devices(self):
        c = fragment("C1 A 0 1p\n* Instance Section\nCdev A 0 100p\n.ENDS")
        self.assertEqual(len(c.capacitors), 1)

    def test_gzip(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "demo.dspf.gz"
            path.write_bytes(gzip.compress(DEMO.read_bytes()))
            self.assertEqual(read(path).resistors, read(DEMO).resistors)


class DiagnosticTests(unittest.TestCase):
    def test_forward_coupling_and_mutual_cancellation(self):
        demo = read(DEMO)
        report = analysis.compare(demo, "INP", "INN", 10)
        self.assertAlmostEqual(report["metrics"]["mutual_fF"], 2.)
        self.assertAlmostEqual(report["metrics"]["coupling_delta_fF"], 12.)
        rows = report["tables"]["Mismatch by external partner"]
        self.assertEqual([r["partner"] for r in rows], ["CLK"])
        self.assertAlmostEqual(rows[0]["delta_fF"], 12.)
        elements = analysis.inspect_net(demo, "INP", 1)["tables"]["Capacitors by value"]
        self.assertEqual((elements[0]["element"], elements[0]["line"], elements[0]["b_xy"]),
                         ("C_PK1", 14, "4, 9"))

    def test_reversed_cap_and_parallel_physical_devices(self):
        c = fragment("*|S(A:2 9 0)\n*|GROUND_NET VSS\nC0 VSS A 1f\nC1 A A:2 2f\n"
                     "C2 B A 3f\nC3 A B 4f\n*|NET B 0")
        nets, pairs = analysis.cap_inventory(c)
        self.assertAlmostEqual(nets["A"]["internal_fF"], 2.)
        self.assertAlmostEqual(nets["A"]["ground_fF"], 1.)
        self.assertAlmostEqual(pairs["A", "B"], 7.)
        self.assertAlmostEqual(nets["B"]["coupling_fF"], 7.)

    def test_mesh_matches_hand_solution_and_energy(self):
        report = analysis.resistance(read(DEMO), "INP", "M1:G", 20)
        self.assertAlmostEqual(report["metrics"]["effective_ohm"], 15.)
        rows = report["tables"]["Resistor contributions under 1 A"]
        self.assertEqual(rows[0]["element"], "R_P1")
        self.assertAlmostEqual(rows[0]["share_pct"], 45.)
        self.assertAlmostEqual(sum(row["contribution_ohm"] for row in rows), 15.)

    def test_shorts_parallel_islands_and_reverse_current(self):
        c = fragment("R0 A B 0\nR1 C A 10\nR2 B C 10\nR3 D E 99")
        self.assertEqual(analysis.resistance(c, "A", "B", 2)["metrics"]["effective_ohm"], 0.)
        r = analysis.resistance(c, "A", "C", 5)
        self.assertAlmostEqual(r["metrics"]["effective_ohm"], 5.)
        amps = {row["element"]: row["current_A"] for row in next(iter(r["tables"].values()))}
        self.assertEqual(amps, {"R1": -.5, "R2": .5})
        with self.assertRaisesRegex(ValueError, "no resistive connection"):
            analysis.resistance(c, "A", "D", 1)

    def test_escaped_net_names_in_report(self):
        doc = html_page([analysis.summary(fragment("C1 A <clk> 1p\n*|NET <clk> 0"), 10)])
        self.assertIn("&lt;clk&gt;", doc)
        self.assertNotIn("<clk>", doc)

    def test_cli(self):
        args = [sys.executable, "-m", "rcc_manager"]
        ok = subprocess.run(args + ["summary", str(DEMO), "--json", "--top", "1"],
                            cwd=ROOT, capture_output=True, text=True, check=True)
        report = json.loads(ok.stdout)
        self.assertEqual(report["metrics"]["capacitors"], 7)
        self.assertEqual(len(report["tables"]["Coupled net pairs"]), 1)
        bad = subprocess.run(args + ["net", str(DEMO), "missing"], cwd=ROOT, capture_output=True)
        self.assertEqual(bad.returncode, 2)
        self.assertIn(b"unknown net", bad.stderr)


if __name__ == "__main__":
    unittest.main()
