"""Offline design review with traceable alternatives and revision acceptance."""

from html import escape
import json


def text_review(report):
    lines = [f"Layout ECO review | {report['source']}"]
    for title, state in (("Before", report["baseline"]), ("Revision", report.get("revision"))):
        if state:
            lines.append(title)
            for key, r in state["checks"].items():
                lines.append(f"  {r['status']:10} {key} = {r['value']:.5g} (max {r['maximum']:.5g})")
    for row in report["experiments"]:
        e = row["evidence"]
        lines.append(
            f"{e['element']} (line {e['line']}): {row['inspect_and_edit']} "
            f"Delta peak {row['delta']['peak_mV']:+.4g} mV, path {row['delta']['path_ohm']:+.4g} ohm."
        )
    return "\n".join(lines)


def page(report):
    def h(v):
        return escape(str(v))

    def val(state, key):
        return f"{state['metrics'][key]:.5g}"

    before = report["baseline"]
    after = report.get("revision")
    brief = report["brief"]
    body = [
        f"<h1>Layout ECO review</h1><p><b>{h(brief['clock'])} → {h(brief['victim'])}</b> · "
        f"{h(brief['driver'])} to {h(brief['receiver'])} · {h(report['source'])}</p>",
        f"<p>{brief['swing_V']:g} V clock ramp over {brief['edge_ps']:g} ps, {brief['drive_ohm']:g} Ω quiet driver. "
        "Other nets are held at AC ground. Peaks cover five edge durations.</p>",
    ]
    body.append("<h2>Electrical budgets</h2><table><thead><tr><th>Metric</th><th>Maximum</th><th>Before</th>")
    if after:
        body.append("<th>Revision</th>")
    body.append("</tr></thead><tbody>")
    for key, r in before["checks"].items():
        body.append(f"<tr><th>{h(key)}</th><td>{r['maximum']:.5g}</td>")
        for state in [before] + ([after] if after else []):
            status = state["checks"][key]["status"]
            body.append(f"<td>{val(state,key)} <b class='{status}'>{status}</b></td>")
        body.append("</tr>")
    body.append("</tbody></table>")
    if after:
        body.append(f"<p>Revision evaluated from <code>{h(after['source'])}</code> under the same brief.</p>")
    if report["priorities"]:
        body.append("<h2>First inspection for each exceeded budget</h2><ul>")
        for p in report["priorities"]:
            target = f"<b>{h(p['element'])}</b> · trial {p['projected_value']:.5g}. " if p["element"] else ""
            risks = ", ".join(p.get("other_budget_increases", []))
            body.append(
                f"<li>{h(p['metric'])} · {target}{h(p['action'])} "
                + (f"Also increases {h(risks)}. " if risks else "")
                + (f"New budget risk: {h(', '.join(p['newly_at_risk']))}." if p.get("newly_at_risk") else "")
                + "</li>"
            )
        body.append("</ul>")
    body.append(
        f"<h2>Where to edit</h2><p>Each trial reduces one extracted element by "
        f"{100*report['reduction_fraction']:g}%. Clock-coupling candidates are shortlisted by capacitance and ranked by "
        "simulated receiver-peak change. Resistance candidates are shortlisted by dissipated power and ranked "
        "by recalculated path resistance. Physical edits can move several metrics at once.</p>"
    )
    for row in report["experiments"]:
        e = row["evidence"]
        unit, scale = ("fF", 1e15) if row["kind"] == "C" else ("Ω", 1)
        geometry = row.get("layout", {})
        measured = ""
        if "edge_gap_um" in geometry:
            measured = f"<p>Drawn {h(geometry['layer'])} shapes: edge gap {geometry['edge_gap_um']:.4g} µm across {geometry['facing_edge_length_um']:.4g} µm of facing edges.</p>"
        elif "landing_cuts" in geometry:
            measured = f"<p>Drawn landing: {geometry['landing_cuts']} cut(s) in {geometry['landing_area_um2']:.4g} µm² overlap.</p>"
        elif geometry:
            measured = "<p>Geometry unresolved. Inspect the reported endpoints in the layout viewer.</p>"
        body.append(
            f"<details open><summary>{h(e['element'])} · {row['original_si']*scale:.4g} → "
            f"{row['trial_si']*scale:.4g} {unit}</summary><p>{h(row['inspect_and_edit'])}</p>"
            f"<code>{h(e['a'])} ({h(e.get('a_xy','?'))}) ↔ {h(e['b'])} ({h(e.get('b_xy','?'))}) "
            f"· line {e['line']} {h(e.get('annotation',''))}</code>"
            f"<p>Receiver peak Δ {row['delta']['peak_mV']:+.4g} mV · path Δ {row['delta']['path_ohm']:+.4g} Ω</p>"
            f"{measured}<p>{h(row['collateral_check'])}</p></details>"
        )
    data = json.dumps(report, ensure_ascii=False, allow_nan=False).replace("<", "\\u003c")
    return (
        '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
        "<title>RCC Manager · Layout ECO review</title><style>body{font:16px/1.55 system-ui,sans-serif;max-width:960px;"
        "margin:32px auto;padding:0 20px;color:#193832;background:#f7f8f5}h1{font-size:2.4rem}table{border-collapse:collapse;width:100%}"
        "td,th{text-align:left;padding:8px;border-bottom:1px solid #cad8cf}details{padding:14px;background:white;margin:10px 0}"
        "summary{cursor:pointer;font-weight:700}.pass{color:#12634a}.fail,.near_limit{color:#963719}code{overflow-wrap:anywhere}</style>"
        "<main>"
        + "".join(body)
        + '</main><script type="application/json" id="eco-review">'
        + data
        + "</script></html>"
    )
