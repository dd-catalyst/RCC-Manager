import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from importlib.util import find_spec
from pathlib import Path

from rcc_manager.cli import main


@unittest.skipUnless(find_spec("klayout"), "requires optional KLayout package")
class MarkerTests(unittest.TestCase):
    def test_native_roundtrip(self):
        import klayout.rdb as rdb

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "source.dspf"
            path.write_text("*|NET A 0\n*|S (p 1200 -200)\nC1 p B 3f\nC2 A B 1f\n*|NET B 0\n")
            dest = Path(folder) / "results.lyrdb"
            args = ["net", str(path), "A", "--markers", str(dest), "--coord-unit", "nm", "--cell", "TOP"]
            err = io.StringIO()
            with redirect_stderr(err), redirect_stdout(io.StringIO()):
                self.assertEqual(main(args), 0)
            self.assertIn("1 rows without coordinates", err.getvalue())
            report = rdb.ReportDatabase("")
            report.load(str(dest))
            self.assertEqual((report.top_cell_name, report.num_items()), ("TOP", 1))
            values = list(next(report.each_item()).each_value())
            self.assertIn("C1 | source.dspf:3", [v.string() for v in values if v.is_string()])
            label, = [v.text() for v in values if v.is_text()]
            self.assertEqual(label.string, "p")
            self.assertAlmostEqual(label.x, 1.2)
            self.assertAlmostEqual(label.y, -.2)
            saved = dest.read_bytes()
            path.write_text("*|NET A 0\nC1 A 0 1f\n")
            with redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
                self.assertEqual(main(args), 2)
            self.assertEqual(dest.read_bytes(), saved)
