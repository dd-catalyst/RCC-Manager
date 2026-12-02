"""Small-signal distributed victim RC experiment with a prescribed clock ramp."""

from collections import defaultdict
from math import isfinite
from . import analysis


def probe(circuit, clock, victim, driver, observe, swing, edge_ps, drives, remove_count, *, allow_uncoupled=False):
    import numpy as np
    from scipy.cluster.hierarchy import DisjointSet
    from scipy.sparse import coo_matrix
    from scipy.sparse.linalg import splu

    analysis.check_net(circuit, clock)
    analysis.check_net(circuit, victim)
    if clock == victim or not observe or remove_count < 1:
        raise ValueError("choose distinct nets, at least one receiver and a positive attribution count")
    if not drives or not all(isfinite(v) and v > 0 for v in [swing, edge_ps, *drives]):
        raise ValueError("positive finite edge duration, clock swing and drive resistances are required")
    for node in [driver, *observe]:
        if circuit.owners.get(node) != victim:
            raise ValueError(f"endpoint {node!r} does not belong to {victim}")
    resistors = [r for r in circuit.resistors if r.net == victim]
    nodes = {driver, *observe}
    for r in resistors:
        nodes.update((r.a, r.b))
    caps = []
    for cap in circuit.capacitors:
        a, b = analysis.cap_nets(circuit, cap)
        if victim not in (a, b):
            continue
        own = cap.a if a == victim else cap.b
        other = cap.b if a == victim else cap.a
        partner = b if a == victim else a
        nodes.add(own)
        if partner == victim:
            nodes.add(other)
        caps.append((cap, own, other, partner))
    shorts = DisjointSet(nodes)
    connected = DisjointSet(nodes)
    for r in resistors:
        connected.merge(r.a, r.b)
        if r.value == 0:
            shorts.merge(r.a, r.b)
    if len(connected.subset(driver)) != len(nodes):
        raise ValueError("victim has separate resistive islands; choose a connected extracted domain")
    index = {n: i for i, n in enumerate(sorted({shorts[n] for n in nodes}))}

    def at(node):
        return index[shorts[node]]

    size = len(index)

    def matrix(stamps):
        i, j, v = zip(*((a, b, value) for (a, b), value in stamps.items()))
        return coo_matrix((v, (i, j)), shape=(size, size)).tocsc()

    def stamp(store, a, b, value):
        store[a, a] += value
        if b is not None:
            store[b, b] += value
            store[a, b] -= value
            store[b, a] -= value

    conductance = defaultdict(float)
    for r in resistors:
        if r.value and at(r.a) != at(r.b):
            stamp(conductance, at(r.a), at(r.b), 1 / r.value)
    capacitance = defaultdict(float)
    injections = []
    for cap, own, other, partner in caps:
        stamp(capacitance, at(own), at(other) if partner == victim else None, cap.value)
        if partner == clock and cap.value > 0:
            injections.append((cap, at(own)))
    if not injections and not allow_uncoupled:
        raise ValueError("no direct coupling from clock to victim")
    injections.sort(key=lambda item: (-item[0].value, item[0].line))
    selected = injections[:remove_count]
    rhs = np.zeros((size, 2))
    for k, (cap, i) in enumerate(injections):
        rhs[i, 0] += cap.value
        if k >= remove_count:
            rhs[i, 1] += cap.value
    rhs *= swing / (edge_ps * 1e-12)
    obs = np.array([at(n) for n in observe])
    c = matrix(capacitance) if capacitance else coo_matrix((size,size)).tocsc()

    def simulate(drive, steps):
        stamps = conductance.copy()
        stamp(stamps, at(driver), None, 1 / drive)
        dt = edge_ps * 1e-12 / steps
        history = c / dt
        solver = splu(matrix(stamps) + history)
        volts = np.zeros((size, 2))
        peak = np.zeros((len(obs), 2))
        times = np.zeros_like(peak)
        for tick in range(1, 5 * steps + 1):
            current = history @ volts
            if tick <= steps:
                current += rhs
            volts = solver.solve(current)
            sample = np.abs(volts[obs]) * 1000
            times = np.where(sample > peak, tick * edge_ps / steps, times)
            peak = np.maximum(peak, sample)
        if not np.isfinite(peak).all():
            raise ValueError("transient solve produced nonfinite voltages")
        return peak, times

    results = []
    for drive in drives:
        coarse, _ = simulate(drive, 100)
        peak, times = simulate(drive, 200)
        error = float(np.max(np.abs(coarse - peak)))
        worst = int(np.argmax(peak[:, 0]))
        results.append(
            dict(
                rdrive_ohm=drive,
                receiver=observe[worst],
                peak_mV=float(peak[worst, 0]),
                peak_time_ps=float(times[worst, 0]),
                remaining_peak_mV=float(peak[worst, 1]),
                step_refinement_max_delta_mV=error,
                receivers=[
                    dict(node=n, peak_mV=float(p[0]), remaining_peak_mV=float(p[1]))
                    for n, p in zip(observe, peak)
                ],
            )
        )
    return dict(
        schema="rcc.clock-probe.v1",
        source=circuit.source,
        clock=clock,
        victim=victim,
        driver=driver,
        swing_V=swing,
        edge_ps=edge_ps,
        window_ps=5 * edge_ps,
        dt_ps=edge_ps / 200,
        victim_resistors=len(resistors),
        resistive_nodes=size,
        cc_fF=sum(p.value for p, _ in injections) * 1e15,
        coupling_elements=len(injections),
        drive_cases=results,
        held_quiet=[dict(analysis.evidence(circuit, p), fF=p.value * 1e15) for p, _ in selected],
        intervention="Hold only the selected capacitor aggressor terminals quiet. Retain their load. Other clock terminals follow the same ramp.",
        assumptions="Linear extracted victim RC, quiet Thevenin driver, uniform aggressor edge, all other nets AC-grounded, no additional transistor model.",
    )
