"""Screen extracted inter-net capacitances for clock feedthrough candidates."""

import json
import math
import re
from collections import defaultdict
from pathlib import Path
from statistics import median

from . import analysis
from .dspf import read


RAIL = re.compile(r"^(?:[AD]?V(?:DD|SS)|VCC|VEE|GND|GROUND)", re.I)
CLOCK = re.compile(r"^(?:CLK|CLOCK|CKIN|CKOUT|CKBUF|PHI|CK(?:$|[_\d]))", re.I)
CLOCK_CONTROL = re.compile(r"^(?:CLK|CLOCK)[_]*(?:SEL|EN|ALIGN|MODE|TRIM|GATE)", re.I)
ANONYMOUS = re.compile(r"^(?:\d+|(?:NET|N)_?\d+)(?:__\d+)?$", re.I)


def nonnegative(value, field):
    if (
        isinstance(value, bool)
        or not isinstance(value, (float, int))
        or not math.isfinite(value)
        or value < 0
    ):
        raise ValueError(f"{field} must be a finite nonnegative number")
    return value


def load_inventory(path):
    if path.suffix.lower() != ".json":
        circuit = read(path)
        metrics, pairs = analysis.cap_inventory(circuit)
        best = {}
        for part in circuit.capacitors:
            a, b = analysis.cap_nets(circuit, part)
            if a is None or b is None or a == b:
                continue
            key = tuple(sorted((a, b)))
            if key not in best or part.value > best[key].value:
                best[key] = part
        traces = {}
        for key, part in best.items():
            a, b = analysis.cap_nets(circuit, part)
            traces[key] = dict(analysis.evidence(circuit, part), a_net=a, b_net=b, fF=part.value * 1e15)
        return circuit.source, metrics, pairs, traces

    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schema") != "rcc.coupling-inventory.v1":
        raise ValueError("expected a complete rcc.coupling-inventory.v1 inventory")
    metrics = data.get("nets")
    if not isinstance(metrics, dict) or not metrics or not isinstance(data.get("pairs"), list):
        raise ValueError("expected nets and pairs in the inventory")
    pairs, traces, incident = {}, {}, defaultdict(float)
    for row in data["pairs"]:
        if not isinstance(row, list) or len(row) not in (3, 4):
            raise ValueError("expected [net_a, net_b, coupling_fF, optional evidence]")
        a, b, value = row[:3]
        if not isinstance(a, str) or not isinstance(b, str) or a not in metrics or b not in metrics or a == b:
            raise ValueError("unknown or identical pair endpoints")
        key = tuple(sorted((a, b)))
        if key in pairs:
            raise ValueError(f"duplicate physical pair {key}")
        pairs[key] = nonnegative(value, "coupling_fF")
        incident[a] += value
        incident[b] += value
        if len(row) == 4:
            trace = row[3]
            if not isinstance(trace, dict) or not isinstance(trace.get("line"), int) or trace["line"] < 1:
                raise ValueError(f"missing evidence line for {key}")
            traces[key] = trace
    for net, row in metrics.items():
        if not isinstance(row, dict):
            raise ValueError(f"invalid metrics for {net}")
        nonnegative(row.get("ground_fF"), "ground_fF")
        total = nonnegative(row.get("coupling_fF"), "coupling_fF")
        if not math.isclose(total, incident[net], rel_tol=1e-8, abs_tol=1e-10):
            raise ValueError(f"incomplete coupling inventory for {net}")
    return data.get("source", path.name), metrics, pairs, traces


def roles_for(metrics, profile):
    if not isinstance(profile, dict) or set(profile) - {
        "clocks",
        "rails",
        "signals",
        "ignore",
        "differential_pairs",
    }:
        raise ValueError("invalid roles profile keys")
    sets = {}
    for key in ("clocks", "rails", "signals", "ignore"):
        entries = profile.get(key, [])
        if not isinstance(entries, list) or any(not isinstance(n, str) or n not in metrics for n in entries):
            raise ValueError(f"{key} must list exact extracted net names")
        sets[key] = set(entries)
    explicit = {}
    for role, names in sets.items():
        for n in names:
            if n in explicit:
                raise ValueError(f"conflicting roles for {n}")
            explicit[n] = role
    roles = {}
    for net in metrics:
        leaf = net.rsplit("/", 1)[-1]
        if net in explicit:
            role = explicit[net]
        elif RAIL.match(leaf):
            role = "rails"
        elif CLOCK_CONTROL.match(leaf):
            role = "ignore"
        elif CLOCK.match(leaf):
            role = "ignore" if "clocks" in profile else "clocks"
        elif ANONYMOUS.fullmatch(leaf):
            role = "anonymous"
        else:
            role = "signals"
        roles[net] = role
    differential = profile.get("differential_pairs", [])
    if not isinstance(differential, list):
        raise ValueError("differential_pairs must be a list")
    for pair in differential:
        if (
            not isinstance(pair, list)
            or len(pair) != 2
            or pair[0] == pair[1]
            or any(not isinstance(n, str) or roles.get(n) not in ("signals", "anonymous") for n in pair)
        ):
            raise ValueError("expected two distinct victim nets per differential pair")
    return roles, differential


def screen(source, metrics, pairs, traces, profile, min_ff, min_pct, large_ff, limit):
    for value, key in ((min_ff, "min_ff"), (min_pct, "min_pct"), (large_ff, "large_ff")):
        nonnegative(value, key)
    if min_pct > 100 or large_ff < min_ff or limit < 1:
        raise ValueError("require min_pct <= 100, large_ff >= min_ff and top >= 1")
    roles, differential = roles_for(metrics, profile)
    clocks = sorted(n for n in roles if roles[n] == "clocks")
    loads = {n: m["ground_fF"] + m["coupling_fF"] for n, m in metrics.items()}
    rows, anonymous = [], []
    exposures = defaultdict(dict)
    for (a, b), value in pairs.items():
        if roles[a] == "clocks":
            clock, victim = a, b
        elif roles[b] == "clocks":
            clock, victim = b, a
        else:
            continue
        if roles[victim] not in ("signals", "anonymous") or value <= 0:
            continue
        share = 100 * value / loads[victim]
        row = dict(
            victim=victim,
            clock=clock,
            cc_fF=value,
            load_fF=loads[victim],
            share_pct=share,
            evidence=traces.get((a, b)),
        )
        exposures[victim][clock] = row
        reasons = []
        if value >= min_ff and share >= min_pct:
            reasons.append("large_fraction")
        if value >= large_ff:
            reasons.append("large_absolute")
        if reasons:
            row["reasons"] = reasons
            (anonymous if roles[victim] == "anonymous" else rows).append(row)
    families = defaultdict(list)
    for clock in clocks:
        bus = re.fullmatch(r"(.+)(?:<(\d+)>|\[(\d+)\])", clock)
        if bus:
            families[bus[1]].append(clock)
    by_clock = {clock: group for group in families.values() for clock in group}
    for row in rows + anonymous:
        clock, victim = row["clock"], row["victim"]
        others = [n for n in by_clock.get(clock, []) if n != clock]
        if len(others) >= 3:
            values = [exposures[victim].get(n, {}).get("cc_fF", 0.0) for n in others]
            reference = median(values)
            row["clock_bus_peers"] = dict(
                other_clocks=len(others),
                coupled_peers=sum(v > 0 for v in values),
                median_fF=reference,
                ratio=row["cc_fF"] / reference if reference else None,
            )
        row["next_probe"] = dict(
            command="clock-probe",
            clock=clock,
            victim=victim,
            requires=[
                "driver endpoint",
                "receiver endpoints",
                "clock swing and rise time",
                "victim drive resistance",
            ],
        )
    by_share = lambda r: (-r["share_pct"], -r["cc_fF"], r["victim"], r["clock"])
    by_size = lambda r: (-r["cc_fF"], -r["share_pct"], r["victim"], r["clock"])
    comparisons = []
    for left, right in differential:
        details = []
        for clock in sorted(exposures[left].keys() | exposures[right].keys()):
            lrow = exposures[left].get(clock, {})
            rrow = exposures[right].get(clock, {})
            lcap, rcap = lrow.get("cc_fF", 0.0), rrow.get("cc_fF", 0.0)
            delta = lrow.get("share_pct", 0.0) - rrow.get("share_pct", 0.0)
            details.append(
                dict(
                    clock=clock,
                    left_fF=lcap,
                    right_fF=rcap,
                    delta_fF=lcap - rcap,
                    share_delta_pp=delta,
                    left_evidence=lrow.get("evidence"),
                    right_evidence=rrow.get("evidence"),
                )
            )
        details.sort(key=lambda r: (-abs(r["share_delta_pp"]), -abs(r["delta_fF"]), r["clock"]))
        comparisons.append(
            dict(
                left=left,
                right=right,
                left_clock_fF=sum(r["left_fF"] for r in details),
                right_clock_fF=sum(r["right_fF"] for r in details),
                clocks_with_coupling=len(details),
                by_asymmetry=details[:limit],
            )
        )
    return dict(
        schema="rcc.clock-diagnosis.v1",
        source=source,
        clock_basis="explicit" if "clocks" in profile else "name inference",
        clocks=clocks,
        thresholds=dict(min_ff=min_ff, min_pct=min_pct, large_ff=large_ff),
        coverage=dict(
            nets=len(metrics),
            physical_pairs=len(pairs),
            clock_to_victim_pairs=sum(map(len, exposures.values())),
            named_matches=len(rows),
            anonymous_matches=len(anonymous),
            rails=sum(v == "rails" for v in roles.values()),
        ),
        by_fraction=sorted(rows, key=by_share)[:limit],
        by_capacitance=sorted(rows, key=by_size)[:limit],
        anonymous_by_fraction=sorted(anonymous, key=by_share)[:limit],
        differential=comparisons,
        interpretation="Static coupling screen. Load is reference plus all incident inter-net capacitance. Verify switching direction, victim impedance, device loads and timing before inferring noise.",
    )


def text_report(report):
    lines = [f"Clock coupling screen | {report['source']}", str(report["coverage"])]
    for title, key in (
        ("Named victims by fraction", "by_fraction"),
        ("Named victims by capacitance", "by_capacitance"),
        ("Anonymous victims by fraction", "anonymous_by_fraction"),
    ):
        lines.append(title)
        for r in report[key]:
            lines.append(f"  {r['clock']} -> {r['victim']}  {r['cc_fF']:.5g} fF  {r['share_pct']:.3g}%")
    for d in report["differential"]:
        lines.append(f"{d['left']} / {d['right']}  {d['clocks_with_coupling']} directly coupled clocks")
    lines.append(report["interpretation"])
    return "\n".join(lines)


def add_edge_scenario(report, swing_v, edge_ps, resistances, extra_load_ff):
    """Peak at the end of a linear clock ramp into a shunted lumped victim."""
    for value, label in ((swing_v, "swing_v"), (edge_ps, "edge_ps"), (extra_load_ff, "extra_load_ff")):
        nonnegative(value, label)
    if edge_ps == 0 or not resistances:
        raise ValueError("a scenario requires positive edge duration and victim drive resistance(s)")
    for resistance in resistances:
        nonnegative(resistance, "rdrive_ohm")
    report["edge_scenario"] = dict(
        swing_V=swing_v,
        edge_ps=edge_ps,
        rdrive_ohm=resistances,
        extra_load_fF=extra_load_ff,
        model="quiet Thevenin victim, linear aggressor ramp, all other nodes AC-grounded",
    )
    for key in ("by_fraction", "by_capacitance", "anonymous_by_fraction"):
        for row in report[key]:
            charge = row["cc_fF"] * swing_v
            load = row["load_fF"] + extra_load_ff
            row["charge_fC"] = charge
            peaks = []
            for resistance in resistances:
                tau_ps = resistance * load * 0.001
                factor = 0.0
                if tau_ps:
                    x = edge_ps / tau_ps
                    factor = -math.expm1(-x) / x if x else 1.0
                peaks.append(dict(rdrive_ohm=resistance, peak_mV=1000 * charge / load * factor))
            row["scenario_peaks"] = peaks
