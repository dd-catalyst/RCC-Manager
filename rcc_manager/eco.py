"""Evaluate targeted layout ECO hypotheses against an electrical design brief."""

from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import json
import math
import re

from . import analysis
from .clock_probe import probe
from .dspf import read


METRICS = ("peak_mV", "path_ohm", "clock_cc_fF", "load_delta_fF", "clock_cc_delta_fF", "path_delta_ohm")
MATCH_METRICS = METRICS[3:]


def number(value, name, *, positive=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number")
    if value < 0 or (positive and value == 0):
        raise ValueError(f"invalid {name}")
    return value


def validate(brief):
    required = {"clock", "victim", "driver", "receiver", "swing_V", "edge_ps", "drive_ohm", "limits"}
    if not isinstance(brief, dict) or not required <= brief.keys() or brief.keys() - required - {"matched"}:
        raise ValueError("invalid ECO brief fields")
    for k in ("clock", "victim", "driver", "receiver"):
        if not isinstance(brief[k], str) or not brief[k]:
            raise ValueError(f"invalid {k}")
    for k in ("swing_V", "edge_ps", "drive_ohm"):
        number(brief[k], k, positive=True)
    match = brief.get("matched")
    if "matched" in brief:
        if (
            not isinstance(match, dict)
            or set(match) != {"net", "driver", "receiver"}
            or any(not isinstance(v, str) or not v for v in match.values())
            or match["net"] in (brief["victim"], brief["clock"])
        ):
            raise ValueError("matched requires a distinct net and its driver and receiver")
    limits = brief["limits"]
    if not isinstance(limits, dict) or set(limits) - set(METRICS):
        raise ValueError("limits must map supported metrics to maxima")
    for k, v in limits.items():
        number(v, k)
        if k in MATCH_METRICS and match is None:
            raise ValueError(f"{k} requires a matched reference")


def load_and_hash(path):
    h = sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return read(path), h.hexdigest()


def evaluate(c, brief):
    clk, victim, driver, sink = (brief[k] for k in ("clock", "victim", "driver", "receiver"))
    transient = probe(
        c,
        clk,
        victim,
        driver,
        [sink],
        brief["swing_V"],
        brief["edge_ps"],
        [brief["drive_ohm"]],
        1,
        allow_uncoupled=True,
    )["drive_cases"][0]
    path = analysis.resistance(c, driver, sink, len(c.resistors))
    nets, pairs = analysis.cap_inventory(c)

    def cc(n):
        return pairs.get(tuple(sorted((clk, n))), 0.0)

    def load(n):
        return nets[n]["ground_fF"] + nets[n]["coupling_fF"]

    values = dict(
        peak_mV=transient["peak_mV"], path_ohm=path["metrics"]["effective_ohm"], clock_cc_fF=cc(victim)
    )
    if "matched" in brief:
        m = brief["matched"]
        if any(c.owners.get(m[k]) != m["net"] for k in ("driver", "receiver")):
            raise ValueError("matched endpoints must belong to the reference net")
        ref = analysis.resistance(c, m["driver"], m["receiver"], 1)["metrics"]["effective_ohm"]
        values.update(
            load_delta_fF=abs(load(victim) - load(m["net"])),
            clock_cc_delta_fF=abs(cc(victim) - cc(m["net"])),
            path_delta_ohm=abs(values["path_ohm"] - ref),
        )
    uncertainty = transient["step_refinement_max_delta_mV"]
    checks = {}
    for metric, limit in brief["limits"].items():
        v = values[metric]
        decision = "pass" if v <= limit else "fail"
        if metric == "peak_mV" and uncertainty and abs(v - limit) <= uncertainty:
            decision = "near_limit"
        checks[metric] = {"value": v, "maximum": limit, "status": decision}
    return (
        dict(
            metrics=values,
            checks=checks,
            all_within_budget=all(r["status"] == "pass" for r in checks.values()) if checks else None,
            step_refinement_delta_mV=uncertainty,
        ),
        path["tables"]["Resistor contributions under 1 A"],
    )


def layout_action(part, kind):
    annotations = dict(re.findall(r"\$(\w+)=([^\s]+)", part.annotation))
    if kind == "C":
        layers = annotations.get("layers", "").split("/")
        if len(layers) == 2 and layers[0] == layers[1]:
            return (
                "Inspect the same-layer parallel run between these endpoints. Shorten the common run or increase lateral spacing.",
                "Re-extract the opposite leg and adjacent nets. Check added jog resistance and clock loading.",
            )
        if len(layers) == 2:
            return (
                "Inspect facing shapes on the two reported layers. Reduce overlap or cross the sensitive route at right angles.",
                "Check the vias introduced by a layer change and the new coupling to the next layer.",
            )
        return (
            "Cross-probe both capacitor terminals and identify lateral run or broadside overlap before choosing a reroute.",
            "If shielding is viable, verify a quiet low-impedance return, added victim load and matching.",
        )
    if annotations.get("kind", "").lower() == "via" or "VIA" in annotations.get("layer", "").upper():
        return (
            "Inspect this via landing for a single cut, asymmetric arrays and neck-down on either side. Fit additional legal cuts where possible.",
            "Verify enclosure, current sharing, landing resistance and the equivalent path on the matched leg.",
        )
    return (
        "Inspect this current-carrying segment for a neck-down or detour. Widen locally, shorten it or provide a parallel strap.",
        "Check spacing to the aggressor, added capacitance, matched path resistance and current density after extraction.",
    )


def review(before, brief_file, after=None, top=3, reduction=0.5):
    if top < 1 or not 0 < reduction <= 1:
        raise ValueError("top must be positive and reduction must be in (0, 1]")
    brief = json.loads(Path(brief_file).read_text(encoding="utf-8-sig"))
    validate(brief)
    c, fingerprint = load_and_hash(before)
    baseline, branches = evaluate(c, brief)
    pair = {brief["clock"], brief["victim"]}
    caps = sorted(
        (p for p in c.capacitors if set(analysis.cap_nets(c, p)) == pair and p.value > 0),
        key=lambda p: (-p.value, p.line),
    )
    branch_by_name = {r["element"]: r for r in branches if r["contribution_ohm"] > 0}
    resistor_by_name = {p.name: p for p in c.resistors if p.name in branch_by_name}
    resistors = [resistor_by_name[n] for n in list(branch_by_name)[:top]]
    out = dict(
        schema="rcc.eco-review.v1",
        source=c.source,
        baseline_sha256=fingerprint,
        brief=brief,
        baseline=baseline,
        reduction_fraction=reduction,
        screened=dict(
            coupling_elements=len(caps),
            positive_contribution_resistors=len(branch_by_name),
            max_evaluated_per_kind=top,
        ),
        experiments=[],
    )
    for kind, selected in (("C", caps[:top]), ("R", resistors)):
        for part in selected:
            members = c.capacitors if kind == "C" else c.resistors
            changed = [replace(p, value=p.value * (1 - reduction)) if p is part else p for p in members]
            candidate = replace(c, **{"capacitors" if kind == "C" else "resistors": changed})
            trial, _ = evaluate(candidate, brief)
            action, guard = layout_action(part, kind)
            row = dict(
                kind=kind,
                evidence=analysis.evidence(c, part),
                original_si=part.value,
                trial_si=part.value * (1 - reduction),
                delta={k: v - baseline["metrics"][k] for k, v in trial["metrics"].items()},
                trial=trial,
                inspect_and_edit=action,
                collateral_check=guard,
            )
            if kind == "R":
                row["baseline_power_share_pct"] = branch_by_name[part.name]["share_pct"]
            out["experiments"].append(row)
    # Rank clock edits by receiver response and wire/via edits by actual path gain.
    out["experiments"].sort(
        key=lambda r: (
            r["kind"],
            r["delta"]["peak_mV" if r["kind"] == "C" else "path_ohm"],
            r["evidence"]["line"],
        )
    )
    out["priorities"] = []
    for metric, check in baseline["checks"].items():
        if check["status"] == "pass":
            continue
        choices = []
        for row in out["experiments"]:
            gain = -row["delta"][metric]
            if gain <= max(1e-12, abs(check["value"]) * 1e-10):
                continue
            if (
                metric == "peak_mV"
                and gain <= baseline["step_refinement_delta_mV"] + row["trial"]["step_refinement_delta_mV"]
            ):
                continue
            regressed = [
                k
                for k, r in row["trial"]["checks"].items()
                if r["status"] != "pass" and baseline["checks"][k]["status"] == "pass"
            ]
            choices.append((len(regressed), -gain, row["evidence"]["line"], regressed, row))
        if choices:
            _, _, _, regressed, choice = min(choices, key=lambda c: c[:3])
            out["priorities"].append(
                dict(
                    metric=metric,
                    element=choice["evidence"]["element"],
                    projected_value=choice["trial"]["metrics"][metric],
                    newly_at_risk=regressed,
                    other_budget_increases=[
                        k
                        for k in brief["limits"]
                        if k != metric and choice["delta"][k] > max(1e-12, baseline["metrics"][k] * 1e-10)
                    ],
                    action=choice["inspect_and_edit"],
                )
            )
        else:
            out["priorities"].append(
                dict(
                    metric=metric,
                    element=None,
                    action="No resolved improvement among the shortlisted single-element reductions. Inspect both paths and their environment.",
                )
            )
    if after is not None:
        revised, digest = load_and_hash(after)
        measured, _ = evaluate(revised, brief)
        out["revision"] = dict(
            source=revised.source,
            sha256=digest,
            **measured,
            delta={k: v - baseline["metrics"][k] for k, v in measured["metrics"].items()},
        )
    return out
