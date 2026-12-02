"""Execute the four backends against RCC Manager's portable reference files."""

import math
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from . import analysis, backends
from .dspf import read
from .markers import write_markers


def project_checks(folder):
    """Replay declarative project cases without running code from a design library."""
    manifest = json.loads((folder / "cases.json").read_text(encoding="utf-8"))
    if manifest.get("schema_version") != 1 or not isinstance(manifest.get("cases"), list) or not manifest["cases"]:
        raise ValueError("cases.json requires schema_version 1 and a non-empty cases list")

    def input_file(name):
        path = folder / name
        # SOS workareas may store real files as symlinks to a managed cache.
        if Path(name).is_absolute() or ".." in Path(name).parts:
            raise ValueError("case inputs must be project-relative paths")
        return path

    results = []
    for case in manifest["cases"]:
        op = case.get("command")
        try:
            src = input_file(case["file"])
            if op == "spef":
                metrics = backends.spef(src, 1)["metrics"]
            elif op == "layers":
                metrics = backends.layers(src, case["net"], case["partner"], 1)["metrics"]
            elif op == "resistance":
                metrics = analysis.resistance(read(src), case["from"], case["to"], 1)["metrics"]
            elif op == "net":
                metrics = analysis.inspect_net(read(src), case["net"], 1)["metrics"]
            elif op == "markers":
                import klayout.rdb as rdb
                circuit = read(src)
                rows = analysis.inspect_net(circuit, case["net"], 25)["tables"]["Capacitors by value"]
                with TemporaryDirectory() as temp:
                    path = Path(temp) / "result.lyrdb"
                    _, skipped = write_markers(circuit, rows, "Capacitors", case["cell"], case["coord_unit"],
                                               path, input_file(case["layout"]))
                    db = rdb.ReportDatabase("")
                    db.load(str(path))
                    metrics = {"markers": db.num_items(), "cell": db.top_cell_name, "skipped": skipped}
            else:
                raise ValueError(f"unsupported case command {op!r}")
            expected = case["expect"]
            if not isinstance(expected, dict) or not expected:
                raise ValueError("each case needs expected metrics")
            observed = {k: metrics[k] for k in expected}
            passed = all(math.isclose(observed[k], v, rel_tol=1e-7, abs_tol=1e-12)
                         if isinstance(v, (int, float)) else observed[k] == v for k, v in expected.items())
            evidence = {"expected": expected, "observed": observed}
        except (OSError, ValueError, KeyError, TypeError, ImportError, RuntimeError, EOFError) as exc:
            passed, evidence = False, str(exc)
        results.append({"backend": case.get("name", op), "status": "pass" if passed else "fail", "evidence": evidence})
    return {"schema_version": 1, "scope": "project_cases", "checks": results,
            "passed": all(row["status"] == "pass" for row in results)}


def verify(folder):
    if (folder / "cases.json").is_file():
        return project_checks(folder)
    def check_resistance():
        report = analysis.resistance(read(folder / "layer_pair.dspf"), "A", "A1", 1)
        value = report["metrics"]["effective_ohm"]
        return math.isclose(value, 15), {"effective_ohm": value}

    def check_markers():
        import klayout.rdb as rdb
        circuit = read(folder / "layer_pair.dspf")
        rows = analysis.inspect_net(circuit, "A", 1)["tables"]["Capacitors by value"]
        with TemporaryDirectory() as temp:
            path = Path(temp) / "pair.lyrdb"
            write_markers(circuit, rows, "Capacitors", "layer_pair", "um", path)
            db = rdb.ReportDatabase("")
            db.load(str(path))
            coords = {v.text().string: [v.text().x, v.text().y] for item in db.each_item()
                      for v in item.each_value() if v.is_text()}
            expected = {"A1": (20.9, 1.1), "B": (1.1, 1.6)}
            match = coords.keys() == expected.keys() and all(
                math.isclose(actual, target, rel_tol=0., abs_tol=1e-9)
                for node in expected for actual, target in zip(coords[node], expected[node]))
            return db.num_items() == 1 and match, coords

    def check_layers():
        path = folder / "layer_pair.dspf"
        for left, right, metals in (("A", "B", ("M1", "M2")), ("B", "A", ("M2", "M1"))):
            report = backends.layers(path, left, right, 2)
            rows = report["tables"]["Layer pairs"]
            if (len(rows) != 1 or (rows[0]["victim_layer"], rows[0]["partner_layer"]) != metals
                    or not math.isclose(rows[0]["fF"], 12)):
                return False, rows
        return True, {"coupling_fF": 12, "directions_checked": 2}

    def check_spef():
        result = backends.spef(folder / "mapped_pair.spef", 10)
        metrics = result["metrics"]
        rows = result["tables"]["Nets by declared capacitance"]
        ok = ([r["net"] for r in rows] == ["A", "B"] and all(r["declared_cap"] == 12 for r in rows)
              and metrics["res_records"] == 2 and metrics["cap_records"] == 2)
        return ok, metrics

    rows = []
    for name, fn in (("SciPy", check_resistance), ("KLayout", check_markers),
                     ("chwa/dspf-parse", check_layers), ("OpenTimer/Parser-SPEF", check_spef)):
        try:
            ok, evidence = fn()
        except (ValueError, OSError, ImportError, RuntimeError, EOFError) as exc:
            ok, evidence = False, str(exc)
        rows.append({"backend": name, "status": "pass" if ok else "fail", "evidence": evidence})
    return {"schema_version": 1, "scope": "synthetic_reference", "checks": rows,
            "passed": all(row["status"] == "pass" for row in rows)}
