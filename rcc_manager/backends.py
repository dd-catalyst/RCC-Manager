"""Adapters for server-installed optional tools. No GUI or SOS session required."""

import json
import math
import shutil
import subprocess
from importlib.metadata import PackageNotFoundError, version

from .analysis import cap_inventory, check_net
from .dspf import read


def inventory():
    rows = []
    for name, capability, package, program in (
            ("SciPy", "resistance", "scipy", None), ("KLayout", "net/resistance --markers", "klayout", None),
            ("chwa/dspf-parse", "layers", None, "rcc-dspf-layers"),
            ("OpenTimer/Parser-SPEF", "spef", None, "rcc-spef")):
        path = shutil.which(program) if program else None
        installed = None
        if package:
            try:
                installed = version(package)
            except PackageNotFoundError:
                pass
        rows.append({"backend": name, "command": capability, "installed": bool(path or installed),
                     "version": installed, "executable": path})
    return {"schema_version": 1, "commands": ["summary", "net", "compare", "resistance",
            "report", "layers", "spef", "locate", "backends", "verify"], "backends": rows}


def run_native(name, *args):
    exe = shutil.which(name)
    if not exe:
        raise ValueError(f"{name} is missing from the server PATH")
    try:
        proc = subprocess.run([exe, *map(str, args)], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=300)
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f"{name} timed out after 300 s") from exc
    if proc.returncode:
        raise ValueError(f"{name} failed ({proc.returncode}): {proc.stderr.strip()[:800]}")
    return proc.stdout


def layers(path, victim, partner, limit):
    circuit = read(path)
    for net in (victim, partner):
        check_net(circuit, net)
    if victim == partner:
        raise ValueError("choose distinct victim and partner nets")
    result = json.loads(run_native("rcc-dspf-layers", path, victim, partner))
    # Upstream may accept only a prefix of an element block. Reject partial parses.
    if (result["capacitors"], result["resistors"]) != (len(circuit.capacitors), len(circuit.resistors)):
        raise ValueError("DSPF dialect mismatch: native and RCC element counts differ")
    _, pairs = cap_inventory(circuit)
    expected = pairs.get(tuple(sorted((victim, partner))), 0.)
    if not math.isclose(expected, result["coupling_fF"], rel_tol=1e-8, abs_tol=1e-12):
        raise ValueError("DSPF dialect mismatch: coupling disagrees with the RCC inventory")
    return {"schema_version": 1, "source": path.name, "analysis": "Coupling layers",
            "metrics": {"backend": result["backend"], "victim": victim, "partner": partner,
                        "coupling_fF": result["coupling_fF"]}, "tables": {"Layer pairs": result["layers"][:limit]}}


def spef(path, limit):
    lines = run_native("rcc-spef", path).splitlines()
    c_unit, r_unit = lines[0].split("\t")
    rows = []
    for line in lines[1:]:
        net, declared, caps, resistors = line.split("\t")
        rows.append({"net": net, "declared_cap": float(declared), "cap_records": int(caps),
                     "res_records": int(resistors)})
    rows.sort(key=lambda r: (-r["declared_cap"], r["net"]))
    return {"schema_version": 1, "source": path.name, "analysis": "SPEF inventory",
            "metrics": {"backend": "OpenTimer/Parser-SPEF", "nets": len(rows),
                        "cap_unit": c_unit, "res_unit": r_unit,
                        "cap_records": sum(r["cap_records"] for r in rows),
                        "res_records": sum(r["res_records"] for r in rows)},
            "tables": {"Nets by declared capacitance": rows[:limit]}}
