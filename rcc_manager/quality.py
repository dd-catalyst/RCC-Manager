"""Structural checks, extraction accounting and revision comparison for flat DSPF."""
from collections import defaultdict
from math import isclose

from .analysis import cap_inventory, evidence
from .dspf import magnitude


def audit(c, limit=25, rel_tol=0.001, abs_ff=0.001, cc_share=1.0):
    if not (0 <= rel_tol < 1 and 0 <= abs_ff < float("inf")):
        raise ValueError("invalid header accounting tolerances")
    if cc_share not in (0, 0.5, 1):
        raise ValueError("header coupling share must be 0, 0.5 or 1")
    metrics, _ = cap_inventory(c)
    nodes = defaultdict(set)
    terminals = set(c.ports) | set(c.pins)
    for n, net in c.owners.items():
        if n != net or n in terminals or n in c.coords:
            nodes[net].add(n)
    edges = defaultdict(list)
    for r in c.resistors:
        edges[r.net].append(r)
        nodes[r.net].update((r.a, r.b))
    for cap in c.capacitors:
        for n in (cap.a, cap.b):
            if n in c.owners and n not in c.ground:
                nodes[c.owners[n]].add(n)
    findings, bridges = [], []
    components = 0
    for net, line in c.nets.items():
        if net in c.declared_cap:
            try:
                declared = magnitude(c.declared_cap[net], "C", line) * 1e15
            except ValueError:
                findings.append(
                    dict(rule="unreadable_header_cap", net=net, line=line, token=c.declared_cap[net])
                )
            else:
                m = metrics[net]
                actual = m["ground_fF"] + cc_share * m["coupling_fF"] + m["internal_fF"]
                if not isclose(actual, declared, rel_tol=rel_tol, abs_tol=abs_ff):
                    findings.append(
                        dict(
                            rule="header_cap_mismatch",
                            net=net,
                            line=line,
                            declared_fF=declared,
                            element_sum_fF=actual,
                            delta_fF=actual - declared,
                        )
                    )
        adjacency = defaultdict(list)
        for k, r in enumerate(edges[net]):
            adjacency[r.a].append((r.b, k))
            adjacency[r.b].append((r.a, k))
        order, low, subpins = {}, {}, {}
        islands = []
        for root in sorted(nodes[net]):
            if root in order:
                continue
            start = len(order)
            local = []
            order[root] = low[root] = start
            subpins[root] = int(root in terminals)
            stack = [(root, None, None, iter(adjacency[root]))]
            while stack:
                n, parent, edge, neighbors = stack[-1]
                link = next(neighbors, None)
                if link is None:
                    stack.pop()
                    if parent is not None:
                        subpins[parent] += subpins[n]
                        low[parent] = min(low[parent], low[n])
                        if low[n] > order[parent] and subpins[n]:
                            local.append((edge, subpins[n]))
                    continue
                dest, k = link
                if k == edge:
                    continue
                if dest in order:
                    low[n] = min(low[n], order[dest])
                    continue
                order[dest] = low[dest] = len(order)
                subpins[dest] = int(dest in terminals)
                stack.append((dest, n, k, iter(adjacency[dest])))
            islands.append(dict(example_node=root, nodes=len(order) - start, terminals=subpins[root]))
            for k, cutpins in local:
                remainder = subpins[root] - cutpins
                if remainder:
                    r = edges[net][k]
                    bridges.append(
                        dict(
                            evidence(c, r),
                            net=net,
                            ohm=r.value,
                            smaller_side_terminals=min(remainder, cutpins),
                        )
                    )
        components += len(islands)
        if len(islands) > 1:
            findings.append(
                dict(
                    rule="multiple_resistive_islands",
                    net=net,
                    line=line,
                    components=len(islands),
                    examples=islands[:limit],
                )
            )
        if not islands:
            findings.append(dict(rule="empty_section", net=net, line=line))
    bridges.sort(key=lambda r: (-r["smaller_side_terminals"], -r["ohm"], r["line"]))
    return dict(
        schema_version=1,
        analysis="Extraction QA and structural analysis",
        source=c.source,
        metrics=dict(
            nets=len(c.nets),
            components=components,
            header_caps=len(c.declared_cap),
            findings=len(findings),
            terminal_bridges=len(bridges),
            rel_tol=rel_tol,
            abs_fF=abs_ff,
            header_coupling_share=cc_share,
        ),
        tables={
            "QA findings": findings[:limit],
            "Single resistor cuts between terminals": bridges[:limit],
            "DSPF provenance": [dict(field=k, value=v) for k, v in sorted(c.metadata.items())],
        },
    )


def revision(before, after, limit=25, before_context=None, after_context=None):
    m0, p0 = cap_inventory(before)
    m1, p1 = cap_inventory(after)
    changed = []
    for net in m0.keys() | m1.keys():
        old, new = m0.get(net, {}), m1.get(net, {})
        row = dict(
            net=net,
            state="added" if not old else "removed" if not new else "changed",
            before_line=before.nets.get(net),
            after_line=after.nets.get(net),
        )
        for key in ("ground_fF", "coupling_fF", "internal_fF", "resistors"):
            a, b = old.get(key, 0), new.get(key, 0)
            row["delta_" + key] = 0 if isclose(a, b, rel_tol=1e-13) else b - a
        if (
            not old
            or not new
            or any(row["delta_" + k] for k in ("ground_fF", "coupling_fF", "internal_fF", "resistors"))
        ):
            changed.append(row)
    changed.sort(
        key=lambda r: (
            -max(abs(r["delta_" + k]) for k in ("ground_fF", "coupling_fF", "internal_fF")),
            r["net"],
        )
    )
    pairs = []
    for k in p0.keys() | p1.keys():
        a, b = p0.get(k, 0), p1.get(k, 0)
        if not isclose(a, b, rel_tol=1e-13):
            pairs.append(dict(net_a=k[0], net_b=k[1], before_fF=a, after_fF=b, delta_fF=b - a))
    pairs.sort(key=lambda r: (-abs(r["delta_fF"]), r["net_a"], r["net_b"]))
    tables = {"Net inventory changes": changed[:limit], "Coupling changes": pairs[:limit]}
    totals = dict(changed_net_inventories=len(changed), changed_pairs=len(pairs))
    touched = defaultdict(lambda: {"R": 0, "C": 0})
    for kind, old, new, scale, unit in (
        ("R", before.resistors, after.resistors, 1, "ohm"),
        ("C", before.capacitors, after.capacitors, 1e15, "fF"),
    ):
        old_by_id = {p.name.upper(): p for p in old}
        new_by_id = {p.name.upper(): p for p in new}
        rows = []
        for key in old_by_id.keys() | new_by_id.keys():
            a, b = old_by_id.get(key), new_by_id.get(key)
            av, bv = a.value if a else 0, b.value if b else 0

            def identity(c, p):
                return sorted((c.owners.get(n, n), n) for n in (p.a, p.b))

            rewired = bool(a and b and identity(before, a) != identity(after, b))
            if a and b and not rewired and isclose(av, bv, rel_tol=1e-13):
                continue
            owners = set()
            for design, part in ((before, a), (after, b)):
                if part is not None:
                    owners.update(design.owners[n] for n in (part.a, part.b) if n not in design.ground)
            for net in owners:
                touched[net][kind] += 1
            rows.append(
                dict(
                    element=(b or a).name,
                    status="added" if not a else "removed" if not b else "rewired" if rewired else "resized",
                    before_line=a.line if a else None,
                    after_line=b.line if b else None,
                    before_nodes=[a.a, a.b] if a else None,
                    after_nodes=[b.a, b.b] if b else None,
                    affected_nets=sorted(owners),
                    before_value=av * scale if a else None,
                    after_value=bv * scale if b else None,
                    delta=(bv - av) * scale,
                )
            )
        rows.sort(key=lambda r: (-abs(r["delta"]), r["element"]))
        tables[f"{kind} changes ({unit})"] = rows[:limit]
        totals[f"changed_{kind}_records"] = len(rows)
    tables["Nets touched by changed elements"] = [
        dict(net=n, changed_R=counts["R"], changed_C=counts["C"])
        for n, counts in sorted(touched.items(), key=lambda pair: (-sum(pair[1].values()), pair[0]))[:limit]
    ]
    totals["nets_with_changed_elements"] = len(touched)
    context_rows = []
    for category, first, second in (
        ("header", before.metadata, after.metadata),
        ("manifest", before_context or {}, after_context or {}),
    ):
        for k in sorted(first.keys() | second.keys()):
            context_rows.append(
                dict(
                    origin=category,
                    field=k,
                    before=first.get(k),
                    after=second.get(k),
                    status="same" if k in first and k in second and first[k] == second[k] else "different",
                )
            )
    tables["Extraction context"] = context_rows
    totals["context_differences"] = sum(r["status"] == "different" for r in context_rows)
    return dict(
        schema_version=1,
        analysis="DSPF revision comparison",
        source=f"{before.source} → {after.source}",
        metrics=totals,
        tables=tables,
    )
