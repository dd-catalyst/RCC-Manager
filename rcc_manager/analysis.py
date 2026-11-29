"""Capacitance accounting and DC resistance contribution analysis."""

from collections import defaultdict
from math import isfinite


def evidence(circuit, part):
    row = {"element": part.name, "a": part.a, "b": part.b, "line": part.line}
    for label, node in (("a_xy", part.a), ("b_xy", part.b)):
        if node in circuit.coords:
            row[label] = ", ".join(circuit.coords[node])
    if part.annotation:
        row["annotation"] = part.annotation
    return row


def check_net(circuit, net):
    if net not in circuit.nets:
        raise ValueError(f"unknown net {net!r}")


def cap_nets(circuit, part):
    # None denotes a reference endpoint. A distributed rail subnode keeps its
    # explicit identity unless the extractor designates that node as ground.
    return tuple(None if node in circuit.ground else circuit.owners[node]
                 for node in (part.a, part.b))


def cap_inventory(circuit):
    metrics = {net: {"net": net, "ground_fF": 0., "coupling_fF": 0.,
                     "internal_fF": 0., "resistors": 0} for net in circuit.nets}
    pairs = defaultdict(float)
    for part in circuit.resistors:
        metrics[part.net]["resistors"] += 1
    for part in circuit.capacitors:
        a, b = cap_nets(circuit, part)
        value = part.value * 1e15
        if a is None or b is None:
            owner = a if b is None else b
            if owner is not None:
                metrics[owner]["ground_fF"] += value
        elif a == b:
            metrics[a]["internal_fF"] += value
        else:
            pairs[tuple(sorted((a, b)))] += value
            metrics[a]["coupling_fF"] += value
            metrics[b]["coupling_fF"] += value
    return metrics, pairs


def summary(circuit, limit):
    metrics, pairs = cap_inventory(circuit)
    ranked = sorted(metrics.values(), key=lambda r: (-r["coupling_fF"], r["net"]))
    pair_rows = [{"net_a": a, "net_b": b, "coupling_fF": value}
                 for (a, b), value in sorted(pairs.items(), key=lambda item: -item[1])]
    return {"source": circuit.source, "analysis": "DSPF overview",
            "metrics": {"nets": len(metrics), "resistors": len(circuit.resistors),
                        "capacitors": len(circuit.capacitors), "net_pairs": len(pairs)},
            "tables": {"Nets by incident coupling": ranked[:limit],
                       "Coupled net pairs": pair_rows[:limit]}}


def neighbors(pairs, net):
    return {b if a == net else a: value for (a, b), value in pairs.items() if net in (a, b)}


def inspect_net(circuit, net, limit):
    check_net(circuit, net)
    metrics, pairs = cap_inventory(circuit)
    ranked = sorted(neighbors(pairs, net).items(), key=lambda item: -item[1])
    total = metrics[net]["coupling_fF"]
    partners = [{"partner": other, "coupling_fF": value,
                 "coupling_pct": 100 * value / total if total else 0.} for other, value in ranked]
    caps = []
    for part in circuit.capacitors:
        a, b = cap_nets(circuit, part)
        if net in (a, b):
            other = b if net == a else a
            kind = "ground" if other is None else "internal" if other == net else "coupling"
            caps.append(dict(evidence(circuit, part), kind=kind, partner=other, fF=part.value * 1e15))
    caps.sort(key=lambda row: -row["fF"])
    return {"source": circuit.source, "analysis": "Net inspection", "metrics": metrics[net],
            "tables": {"Coupling partners": partners[:limit], "Capacitors by value": caps[:limit]}}


def compare(circuit, left, right, limit):
    for net in (left, right):
        check_net(circuit, net)
    if left == right:
        raise ValueError("choose two distinct nets")
    metrics, pairs = cap_inventory(circuit)
    a, b = neighbors(pairs, left), neighbors(pairs, right)
    # The capacitor between the compared nets is common to both sides.
    mutual = a.pop(right, 0.)
    b.pop(left, None)
    rows = []
    for other in sorted(a.keys() | b.keys()):
        lval, rval = a.get(other, 0.), b.get(other, 0.)
        rows.append({"partner": other, "left_fF": lval, "right_fF": rval, "delta_fF": lval - rval})
    rows.sort(key=lambda row: -abs(row["delta_fF"]))
    return {"source": circuit.source, "analysis": "Differential comparison",
            "metrics": {"left": left, "right": right, "mutual_fF": mutual,
                        "ground_delta_fF": metrics[left]["ground_fF"] - metrics[right]["ground_fF"],
                        "coupling_delta_fF": metrics[left]["coupling_fF"] - metrics[right]["coupling_fF"]},
            "tables": {"Mismatch by external partner": rows[:limit], "Net totals": [metrics[left], metrics[right]]}}


def resistance(circuit, source, sink, limit):
    for node in (source, sink):
        if node not in circuit.owners:
            raise ValueError(f"unknown resistor endpoint {node!r}")
    net = circuit.owners[source]
    if circuit.owners[sink] != net:
        raise ValueError("endpoints belong to different nets")
    edges = [r for r in circuit.resistors if r.net == net]
    parents = {}

    def root(node):
        while node in parents:
            parent = parents[node]
            parents[node] = parents.get(parent, parent)
            node = parents[node]
        return node

    for r in edges:
        if r.value == 0:
            a, b = root(r.a), root(r.b)
            if a != b:
                parents[a] = b
    start, end = root(source), root(sink)
    result = {"source": circuit.source, "analysis": "Point-to-point resistance",
              "metrics": {"net": net, "from": source, "to": sink, "effective_ohm": 0.},
              "tables": {"Resistor contributions under 1 A": []}}
    if start == end:
        return result

    graph = defaultdict(set)
    branches = []
    for r in edges:
        a, b = root(r.a), root(r.b)
        if a != b:
            branches.append((a, b, r))
            graph[a].add(b)
            graph[b].add(a)
    component, stack = {start}, [start]
    while stack:
        for neighbor in graph[stack.pop()]:
            if neighbor not in component:
                component.add(neighbor)
                stack.append(neighbor)
    if end not in component:
        raise ValueError(f"no resistive connection between {source} and {sink}")
    try:
        import numpy as np
        from scipy.sparse import coo_matrix
        from scipy.sparse.linalg import spsolve
    except ImportError as exc:
        raise ValueError("resistance solve requires a working SciPy installation (pip install .)") from exc

    index = {node: i for i, node in enumerate(sorted(component - {end}))}
    rows, cols, data = [], [], []
    branches = [(a, b, r) for a, b, r in branches if a in component]
    for a, b, r in branches:
        g = 1. / r.value
        for node, other in ((a, b), (b, a)):
            if node != end:
                i = index[node]
                rows.append(i)
                cols.append(i)
                data.append(g)
                if other != end:
                    rows.append(i)
                    cols.append(index[other])
                    data.append(-g)
    n = len(index)
    matrix = coo_matrix((data, (rows, cols)), shape=(n, n)).tocsc()
    current = np.zeros(n)
    current[index[start]] = 1.
    volts = spsolve(matrix, current)
    residual = np.max(np.abs(matrix @ volts - current))
    effective = float(volts[index[start]])
    if not isfinite(effective) or effective <= 0 or not isfinite(residual) or residual > 1e-6:
        raise ValueError("DC solve failed the current-balance check; inspect resistance scales")
    voltage = {node: float(volts[i]) for node, i in index.items()}
    voltage[end] = 0.
    ranking = []
    for a, b, r in branches:
        drop = voltage[a] - voltage[b]
        amps = drop / r.value
        power = drop * amps
        ranking.append(dict(evidence(circuit, r), ohm=r.value, current_A=amps,
                            drop_V=drop, contribution_ohm=power, share_pct=100 * power / effective))
    ranking.sort(key=lambda row: -row["contribution_ohm"])
    result["metrics"].update(effective_ohm=effective, max_kcl_error_A=float(residual))
    result["tables"]["Resistor contributions under 1 A"] = ranking[:limit]
    return result
