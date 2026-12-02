import json
import unittest
from pathlib import Path
from unittest.mock import patch

from rcc_manager import backends


class AdapterTests(unittest.TestCase):
    def test_partial_upstream_parse_is_an_error(self):
        sample = Path(__file__).resolve().parents[1] / "examples" / "layer_pair.dspf"
        for resistors, cap in ((1, 12), (2, 7)):
            result = {"capacitors": 1, "resistors": resistors, "coupling_fF": cap}
            with self.subTest(result=result), patch.object(backends, "run_native", return_value=json.dumps(result)):
                with self.assertRaisesRegex(ValueError, "dialect mismatch"):
                    backends.layers(sample, "A", "B", 1)

    def test_record_totals_precede_top_filter(self):
        with patch.object(backends, "run_native", return_value="1 FF\t1 OHM\nA\t2\t1\t1\nB\t3\t1\t2\n"):
            report = backends.spef(Path("design.spef"), 1)
            self.assertEqual(report["metrics"]["cap_records"], 2)
            self.assertEqual(report["metrics"]["res_records"], 3)
            self.assertEqual(report["tables"]["Nets by declared capacitance"][0]["net"], "B")
