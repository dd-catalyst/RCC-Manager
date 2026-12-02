"""Boundary-aware terminal group resistance and instance pin parasitic comparison."""
from collections import defaultdict
from dataclasses import replace
import re

from . import analysis
from .dspf import Element


def group_resistance(c, sources, sinks, limit=25):
    left, right = list(dict.fromkeys(sources)), list(dict.fromkeys(sinks))
    if not left or not right or set(left) & set(right):
        raise ValueError("supply two nonempty, disjoint groups of terminals")
    owners = {c.owners.get(n) for n in left + right}
    if None in owners or len(owners) != 1:
        raise ValueError("all group terminals must belong to one known resistor net")
    net = owners.pop()
    links = [
        Element("ideal group tie", nodes[0], n, 0.0, 0, net, "") for nodes in (left, right) for n in nodes[1:]
    ]
    # The existing power attribution solver contracts all zero-ohm links first.
    scoped = replace(c, resistors=[r for r in c.resistors if r.net == net] + links)
    result = analysis.resistance(scoped, left[0], right[0], len(scoped.resistors))
    key = "Resistor contributions under 1 A"
    grouped = defaultdict(float)
    for r in result["tables"][key]:
        layer = re.search(r"(?:^|\s)\$layer=([^\s]+)", r.get("annotation", ""), re.I)
        grouped[layer[1] if layer else "(unannotated)"] += r["contribution_ohm"]
    result["tables"][key] = result["tables"][key][:limit]
    result["tables"]["Path contribution by layer"] = [
        dict(layer=k, contribution_ohm=v) for k, v in sorted(grouped.items(), key=lambda item: -item[1])
    ]
    result.update(analysis="Equipotential terminal group resistance", schema_version=1)
    result["metrics"].update(
        source_group=left,
        sink_group=right,
        boundary="Each terminal group is an ideal strap, other ports open",
    )
    return result


def device_match(c, left, right, anchors=None, limit=25, drive_ohm=None, stop_ps=None, trials=0):
    if left == right:
        raise ValueError("select distinct instances")
    if (drive_ohm is None) != (stop_ps is None):
        raise ValueError("pin timing requires both --drive-ohm and --stop-ps")
    if trials < 0 or trials and drive_ohm is None:
        raise ValueError("capacitor trials require a timing scenario and a nonnegative count")
    if drive_ohm is not None:
        from .response import positive

        positive(drive_ohm, "drive resistance")
        positive(stop_ps, "step window")
    pins = {left: defaultdict(list), right: defaultdict(list)}
    for n, (inst, pin, line) in c.pins.items():
        if inst in pins:
            pins[inst][pin].append(n)
    if any(not p for p in pins.values()):
        raise ValueError("instance missing from DSPF *|I declarations")
    selected = {n for groups in pins.values() for nodes in groups.values() for n in nodes}
    by_node = defaultdict(list)
    for cap in c.capacitors:
        for n in {cap.a, cap.b} & selected:
            by_node[n].append(cap)
    external = defaultdict(list)
    for n in c.ports:
        external[c.owners[n]].append(n)
    for net, n in (anchors or {}).items():
        if c.owners.get(n) != net:
            raise ValueError(f"anchor {n} is not on {net}")

    def describe(nodes):
        nets = {c.owners[n] for n in nodes}
        if len(nets) != 1:
            raise ValueError("one named device pin spans different resistor nets; inspect the extraction")
        net = nets.pop()
        origin = (anchors or {}).get(net)
        if origin is None and len(external[net]) == 1:
            origin = external[net][0]
        partners = defaultdict(float)
        seen = set()
        reference = 0.0
        for n in nodes:
            for cap in by_node[n]:
                if cap.line in seen:
                    continue
                seen.add(cap.line)
                other = cap.b if n == cap.a else cap.a
                if other in c.ground:
                    reference += cap.value * 1e15
                elif c.owners[other] != net:
                    partners[c.owners[other]] += cap.value * 1e15
        resistance = None
        status = "supply anchor; no unique external port"
        if origin in nodes:
            resistance, status = 0.0, "anchor is a pin node"
        elif origin:
            try:
                resistance = group_resistance(c, [origin], nodes, 1)["metrics"]["effective_ohm"]
                status = "solved"
            except ValueError as exc:
                status = str(exc)
        summary = dict(
            net=net,
            nodes=nodes,
            lines=[c.pins[n][2] for n in nodes],
            anchor=origin,
            path_ohm=resistance,
            path_status=status,
            pin_ground_fF=reference,
            pin_external_fF=sum(partners.values()),
        )
        if drive_ohm is not None and resistance is not None:
            from .response import response

            wave = response(c, origin, nodes, drive_ohm, stop_ps=stop_ps)
            timing = wave["tables"]["Step timing"]
            summary["slowest_t50_ps"] = (
                max(r["t50_ps"] for r in timing) if all(r["t50_ps"] is not None for r in timing) else None
            )
            errors = [r["t50_refinement_delta_ps"] for r in timing]
            summary["max_t50_refinement_delta_ps"] = max(errors) if None not in errors else None
            summary["first_moment_ps"] = max(r["first_moment_ps"] for r in timing)
        return summary, partners

    rows, partners, changes = [], [], []
    for pin in sorted(pins[left].keys() | pins[right].keys()):
        row = {"pin": pin}
        summaries = {}
        loads = {}
        for name, side in ((left, "left"), (right, "right")):
            nodes = pins[name].get(pin)
            if nodes:
                summaries[side], loads[side] = describe(nodes)
                row.update({side + "_" + k: v for k, v in summaries[side].items()})
        row["status"] = (
            "matched"
            if len(summaries) == 2
            else "missing_left"
            if "left" not in summaries
            else "missing_right"
        )
        if row["status"] == "matched":
            a, b = summaries["left"], summaries["right"]
            row["delta_path_ohm"] = (
                a["path_ohm"] - b["path_ohm"] if None not in (a["path_ohm"], b["path_ohm"]) else None
            )
            row["delta_pin_ground_fF"] = a["pin_ground_fF"] - b["pin_ground_fF"]
            row["delta_pin_external_fF"] = a["pin_external_fF"] - b["pin_external_fF"]
            if a.get("slowest_t50_ps") is not None and b.get("slowest_t50_ps") is not None:
                row["delta_t50_ps"] = a["slowest_t50_ps"] - b["slowest_t50_ps"]
                if trials:
                    changes.extend(
                        _skew_trials(c, pin, a, b, drive_ohm, stop_ps, trials, row["delta_t50_ps"])
                    )
            if a["net"] != b["net"]:
                x = loads["left"].pop(b["net"], 0.0)
                y = loads["right"].pop(a["net"], 0.0)
                if x or y:
                    partners.append(
                        dict(
                            pin=pin,
                            role="matched counterpart",
                            left_partner=b["net"],
                            right_partner=a["net"],
                            left_fF=x,
                            right_fF=y,
                            delta_fF=x - y,
                        )
                    )
            for n in loads["left"].keys() | loads["right"].keys():
                x, y = loads["left"].get(n, 0.0), loads["right"].get(n, 0.0)
                partners.append(
                    dict(
                        pin=pin,
                        role="external",
                        left_partner=n,
                        right_partner=n,
                        left_fF=x,
                        right_fF=y,
                        delta_fF=x - y,
                    )
                )
        rows.append(row)
    partners.sort(key=lambda r: (-abs(r["delta_fF"]), r["pin"], r["left_partner"]))
    changes.sort(
        key=lambda r: (r["improvement_ps"] is None, -(r["improvement_ps"] or 0), r["pin"], r["line"])
    )
    return dict(
        schema_version=1,
        source=c.source,
        analysis="Instance pin matching",
        metrics=dict(
            left=left,
            right=right,
            timing_drive_ohm=drive_ohm,
            timing_window_ps=stop_ps,
            matched_pins=sum(r["status"] == "matched" for r in rows),
            missing_pins=sum(r["status"] != "matched" for r in rows),
            skew_trials=len(changes),
        ),
        tables={
            "Pin comparisons": rows,
            "Direct pin coupling by partner": partners[:limit],
            "Pin skew capacitor trials": changes[:limit],
        },
    )


def _skew_trials(c, pin, left, right, drive_ohm, stop_ps, trials, original):
    """Scale one incident capacitor and re-solve both sides under the original boundary."""
    from .response import response

    domains = {left["net"], right["net"]}
    candidates = [
        (i, cap)
        for i, cap in enumerate(c.capacitors)
        if cap.value and domains.intersection(analysis.cap_nets(c, cap))
    ]
    candidates.sort(key=lambda pair: (-pair[1].value, pair[1].line))
    rows = []
    for i, cap in candidates[:trials]:
        caps = c.capacitors.copy()
        caps[i] = replace(cap, value=cap.value * 0.5)
        edited = replace(c, capacitors=caps)
        delays = []
        for side in (left, right):
            report = response(edited, side["anchor"], side["nodes"], drive_ohm, stop_ps=stop_ps)
            times = [r["t50_ps"] for r in report["tables"]["Step timing"]]
            delays.append(max(times) if None not in times else None)
        skew = delays[0] - delays[1] if None not in delays else None
        rows.append(
            dict(
                analysis.evidence(c, cap),
                pin=pin,
                before_fF=cap.value * 1e15,
                trial_fF=cap.value * 0.5e15,
                before_skew_ps=original,
                trial_skew_ps=skew,
                improvement_ps=abs(original) - abs(skew) if skew is not None else None,
            )
        )
    return rows
