"""Sparse nodal small-signal AC transfer and distributed RC step propagation."""
from collections import defaultdict
from math import isfinite

import numpy as np
from scipy.cluster.hierarchy import DisjointSet
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import splu

from .analysis import cap_nets


def positive(value, label):
    if not isfinite(value) or value <= 0:
        raise ValueError(f"{label} must be positive and finite")


def response(circuit, driver, observe, drive_ohm, frequencies=(), stop_ps=None, steps=256, quiet=()):
    """1 V Thevenin source, optional finite quiet terminations, zero initial energy."""
    positive(drive_ohm, "drive resistance")
    if not observe or (not frequencies and stop_ps is None):
        raise ValueError("supply receiver(s) and a frequency or step window")
    for f in frequencies:
        positive(f, "frequency")
    if stop_ps is not None:
        positive(stop_ps, "step window")
    if steps < 4:
        raise ValueError("use at least four time steps")
    terminations = {driver: drive_ohm}
    for n, r in quiet:
        positive(r, "termination")
        if n in terminations:
            raise ValueError(f"duplicate termination at {n}")
        terminations[n] = r
    ports = set(terminations) | set(observe)
    for n in ports:
        if n not in circuit.owners or n in circuit.ground:
            raise ValueError(f"unknown or reference port {n!r}")
    active = {circuit.owners[n] for n in ports}
    nodes = set(ports)
    resistors = [r for r in circuit.resistors if r.net in active]
    for r in resistors:
        if r.a in circuit.ground or r.b in circuit.ground:
            raise ValueError("active resistor domain includes an ideal reference")
        nodes.update((r.a, r.b))
    caps = []
    for cap in circuit.capacitors:
        a, b = cap_nets(circuit, cap)
        if a not in active and b not in active:
            continue
        ends = (cap.a if a in active else None, cap.b if b in active else None)
        nodes.update(n for n in ends if n is not None)
        caps.append((*ends, cap.value))
    shorts, paths = DisjointSet(nodes), DisjointSet(nodes)
    for r in resistors:
        paths.merge(r.a, r.b)
        if r.value == 0:
            shorts.merge(r.a, r.b)
    anchored = {paths[n] for n in terminations}
    if any(paths[n] not in anchored for n in nodes):
        raise ValueError("active network contains a DC-floating island; supply a physical quiet termination")
    index = {n: i for i, n in enumerate(sorted({shorts[n] for n in nodes}))}

    def at(n):
        return None if n is None else index[shorts[n]]

    def stamp(store, a, b, value):
        if a == b:
            return
        if a is not None:
            store[a, a] += value
        if b is not None:
            store[b, b] += value
        if a is not None and b is not None:
            store[a, b] -= value
            store[b, a] -= value

    def matrix(store):
        size = len(index)
        coords = list(store)
        return coo_matrix(
            (list(store.values()), ([a for a, b in coords], [b for a, b in coords])), shape=(size, size)
        ).tocsc()

    cg, cc = defaultdict(float), defaultdict(float)
    for r in resistors:
        if r.value:
            stamp(cg, at(r.a), at(r.b), 1 / r.value)
    for a, b, v in caps:
        stamp(cc, at(a), at(b), v)
    for n, r in terminations.items():
        stamp(cg, at(n), None, 1 / r)
    g, c = matrix(cg), matrix(cc)
    rhs = np.zeros(len(index))
    rhs[at(driver)] = 1 / drive_ohm
    steady = splu(g).solve(rhs)
    obs = [at(n) for n in observe]
    ac = []
    for f in frequencies:
        y = g + 2j * np.pi * f * c
        z = splu(y).solve(rhs.astype(complex))
        if not np.isfinite(z).all():
            raise ValueError("nonfinite AC response")
        for n, i in zip(observe, obs):
            ac.append(
                dict(
                    receiver=n,
                    frequency_Hz=f,
                    gain_V_per_V=float(abs(z[i])),
                    phase_deg=float(np.angle(z[i], deg=True)) if z[i] != 0 else None,
                )
            )
    tables = {"AC transfer": ac}
    if stop_ps is not None:
        # At 0+ an initially uncharged capacitor enforces zero voltage difference.
        # Solve the resulting resistive supernodes to retain instantaneous feedthrough.
        ground_index = len(index)
        initial_groups = DisjointSet(range(ground_index + 1))
        for a, b, v in caps:
            if v:
                initial_groups.merge(
                    ground_index if a is None else at(a), ground_index if b is None else at(b)
                )
        free = {}
        rows, cols = [], []
        for i in range(ground_index):
            group = initial_groups[i]
            if group != initial_groups[ground_index]:
                rows.append(i)
                cols.append(free.setdefault(group, len(free)))
        initial = np.zeros(ground_index)
        if free:
            project = coo_matrix((np.ones(len(rows)), (rows, cols)), shape=(ground_index, len(free))).tocsc()
            initial = project @ splu((project.T @ g @ project).tocsc()).solve(project.T @ rhs)

        def simulate(count):
            h = c / (stop_ps * 1e-12 / count)
            solve = splu(g + h)
            trace = np.empty((count + 1, len(obs)))
            trace[0] = initial[obs]
            v = initial.copy()
            for t in range(1, count + 1):
                v = solve.solve(rhs + h @ v)
                trace[t] = v[obs]
            if not np.isfinite(trace).all():
                raise ValueError("nonfinite transient response")
            return trace

        lo, hi = simulate(steps), simulate(2 * steps)
        dt = stop_ps / (2 * steps)

        def crossing(trace, level, interval):
            hits = np.flatnonzero(trace >= level)
            if hits.size == 0:
                return None
            k = int(hits[0])
            if k == 0:
                return 0.0
            return float(interval * (k - 1 + (level - trace[k - 1]) / (trace[k] - trace[k - 1])))

        moments = splu(g).solve(c @ steady) * 1e12
        delay = []
        for j, (n, i) in enumerate(zip(observe, obs)):
            row = dict(
                receiver=n,
                dc_gain=float(steady[i]),
                peak_abs_V=float(max(abs(hi[:, j]))),
                step_refinement_max_delta_V=float(max(abs(hi[::2, j] - lo[:, j]))),
            )
            for pct in (10, 50, 90):
                threshold = steady[i] * pct / 100
                row[f"t{pct}_ps"] = crossing(hi[:, j], threshold, dt) if threshold > 1e-12 else None
            t50c = crossing(lo[:, j], steady[i] / 2, dt * 2) if steady[i] > 1e-12 else None
            row["t50_refinement_delta_ps"] = (
                abs(row["t50_ps"] - t50c) if None not in (row["t50_ps"], t50c) else None
            )
            row["first_moment_ps"] = float(moments[i] / steady[i]) if steady[i] > 1e-12 else None
            delay.append(row)
        tables["Step timing"] = delay
        # Downsample only the presentation; all integration points determine the thresholds.
        samples = sorted(set(np.linspace(0, 2 * steps, min(201, 2 * steps + 1), dtype=int)))
        tables["Waveform"] = [
            dict(time_ps=float(k * dt), receiver=n, voltage_V=float(hi[k, j]))
            for k in samples
            for j, n in enumerate(observe)
        ]
    return dict(
        schema_version=1,
        analysis="RC transfer and step response",
        source=circuit.source,
        metrics=dict(
            driver=driver,
            drive_ohm=drive_ohm,
            active_nets=sorted(active),
            quiet_terminations=dict(quiet),
            unknowns=len(index),
            window_ps=stop_ps,
            step_ps=stop_ps / (2 * steps) if stop_ps else None,
            boundary="1 V source; nets outside the selected domains held at AC ground",
        ),
        tables=tables,
    )
