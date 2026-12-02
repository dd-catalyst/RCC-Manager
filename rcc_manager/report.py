"""Local text and self-contained HTML presentations of analysis results."""

from html import escape
from collections import defaultdict
from math import log10


def display(value):
    if isinstance(value, float):
        return f"{value:.7g}"
    return "—" if value is None else str(value)


def columns(rows):
    return list(dict.fromkeys(key for row in rows for key in row))


def pin_comparison_table(rows, metrics):
    esc = lambda v: escape(display(v))
    fields = (
        ("nodes", "Physical contacts"), ("anchor", "Drive contact"),
        ("path_ohm", "Access resistance (Ω)"), ("pin_ground_fF", "Local ground capacitance (fF)"),
        ("pin_external_fF", "Local external coupling (fF)"), ("slowest_t50_ps", "Slowest t50 (ps)"),
        ("max_t50_refinement_delta_ps", "t50 change after step refinement (ps)"),
        ("first_moment_ps", "First moment (ps)"), ("lines", "DSPF lines"), ("path_status", "Access solve")
    )
    cards = []
    for row in rows:
        data = []
        for key, label in fields:
            a, b = (row.get(side + "_" + key) for side in ("left", "right"))
            if a is None and b is None:
                continue
            delta = a-b if isinstance(a,(float,int)) and isinstance(b,(float,int)) else None
            if key == "lines":
                delta = None
            data.append(f"<tr><th>{label}</th><td>{esc(a)}</td><td>{esc(b)}</td><td>{esc(delta)}</td></tr>")
        state = {"matched": "both instances", "missing_left": "missing on left",
                 "missing_right": "missing on right"}.get(row["status"], row["status"])
        cards.append(f"<h3>Pin {esc(row['pin'])} · {esc(state)}</h3><div class='scroll'><table>"
                     f"<thead><tr><th>Measurement</th><th>{esc(metrics['left'])}</th><th>{esc(metrics['right'])}</th>"
                     "<th>Left − right</th></tr></thead><tbody>"+"".join(data)+"</tbody></table></div>")
    return "".join(cards)


def skew_finding(report):
    rows = report["tables"].get("Pin skew capacitor trials", [])
    if not rows or (rows[0].get("improvement_ps") or 0) <= 0:
        return ""
    row = rows[0]
    return (f"<aside><b>Inspect {escape(row['element'])} at DSPF line {row['line']}</b>"
            f"<br>For pin {escape(row['pin'])}, reducing this capacitor from {row['before_fF']:.4g} to "
            f"{row['trial_fF']:.4g} fF changes the modeled left − right skew from "
            f"{row['before_skew_ps']:.4g} to {row['trial_skew_ps']:.4g} ps. This edit gives the "
            f"largest absolute skew reduction among the {report['metrics']['skew_trials']} tested pin/element trials.</aside>")


def response_charts(report):
    if report["analysis"] != "RC transfer and step response":
        return ""
    charts=[]
    for key,x,y,title,x_label,y_label in (
        ("Waveform","time_ps","voltage_V","Step propagation","Time (ps)","Receiver (V)"),
        ("AC transfer","frequency_Hz","gain_V_per_V","AC transfer","Frequency (Hz, log scale)","Gain (V/V)"),
    ):
        rows=report["tables"].get(key,[])
        if not rows:
            continue
        groups=defaultdict(list)
        for row in rows:
            groups[row["receiver"]].append((log10(row[x]) if key=="AC transfer" else row[x],row[y]))
        points=[p for trace in groups.values() for p in trace]
        xs,ys=zip(*points)
        left,right=min(xs),max(xs)
        low,high=min(0,min(ys)),max(0,max(ys))
        def screen(px,py):
            return (64+610*((px-left)/(right-left) if right!=left else .5),
                    165-132*(py-low)/(high-low if high!=low else 1))
        labels=[]
        paths=[]
        palette=("#14675d","#b24716","#4656a0","#863b82","#69521b")
        for i,(name,trace) in enumerate(groups.items()):
            color=palette[i%len(palette)]
            pts=[screen(*p) for p in sorted(trace)]
            poly=" ".join(f"{a:.2f},{b:.2f}" for a,b in pts)
            paths.append(f'<polyline points="{poly}" stroke="{color}" fill="none" stroke-width="2.4"><title>{escape(name)}</title></polyline>')
            if left==right or len(pts)==1:
                paths.extend(f'<circle cx="{a:.2f}" cy="{b:.2f}" r="3" fill="{color}"/>' for a,b in pts)
            labels.append(f'<span style="color:{color}">{escape(name)}</span>')
        charts.append(f'<figure><figcaption><b>{title}</b> · '+ " · ".join(labels)+'</figcaption>'
                      f'<svg viewBox="0 0 720 216" style="width:100%;max-width:840px" role="img" aria-label="{title}">'
                      '<path d="M64 33 V165 H674" stroke="#798f87" fill="none"/>'
                      f'<g font-size="12" fill="#29463e"><text x="8" y="19">{y_label}</text><text x="8" y="40">{high:.3g}</text>'
                      f'<text x="8" y="165">{low:.3g}</text><text x="64" y="184">{min(r[x] for r in rows):.3g}</text>'
                      f'<text x="674" y="184" text-anchor="end">{max(r[x] for r in rows):.3g}</text>'
                      f'<text x="365" y="205" text-anchor="middle">{x_label}</text></g>'+''.join(paths)+'</svg></figure>')
    return "".join(charts)


def plain(report):
    lines = [f"{report['analysis']}  |  {report['source']}"]
    lines.extend(f"  {k} = {display(v)}" for k, v in report["metrics"].items())
    for name, rows in report["tables"].items():
        lines.extend(("", name))
        keys = columns(rows)
        if rows:
            lines.append("\t".join(keys))
            lines.extend("\t".join(display(row.get(k)) for k in keys) for row in rows)
        else:
            lines.append("(none)")
    return "\n".join(lines)


def html_page(reports):
    def esc(value):
        return escape(display(value))

    sections = []
    for i, report in enumerate(reports):
        cards = "".join(f"<div><dt>{esc(k)}</dt><dd>{esc(v)}</dd></div>"
                        for k, v in report["metrics"].items())
        tables = []
        for title, rows in report["tables"].items():
            keys = columns(rows)
            headings = "".join(f"<th scope='col'>{esc(key)}</th>" for key in keys)
            body = "".join("<tr>" + "".join(f"<td>{esc(row.get(k))}</td>" for k in keys) + "</tr>"
                           for row in rows)
            table = (f"<div class='scroll'><table><thead><tr>{headings}</tr></thead>"
                     f"<tbody>{body}</tbody></table></div>") if rows else "<p>No entries.</p>"
            if title=="Pin comparisons" and rows:
                table=pin_comparison_table(rows,report["metrics"])
            open_attr = "" if title=="Waveform" else " open"
            tables.append(f"<details{open_attr}><summary>{esc(title)}</summary>{table}</details>")
        sections.append(f"<section id='s{i}'><h2>{esc(report['analysis'])}</h2><code>{esc(report['source'])}</code><dl>{cards}</dl>"
                        + skew_finding(report) + response_charts(report) + "".join(tables) + "</section>")
    links = "".join(f"<a href='#s{i}'>{esc(item['analysis'])}</a>" for i, item in enumerate(reports))
    return """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>RCC Manager · DSPF report</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f6f7f3;color:#192f2c;font:15px/1.5 Inter,Arial,sans-serif}
header,main{max-width:1250px;margin:auto;padding:28px clamp(16px,4vw,58px)}header{border-bottom:1px solid #bac7be}
h1{font-size:clamp(30px,5vw,54px);letter-spacing:-.055em;line-height:1.1;margin:8px 0}
h2{font-size:27px;letter-spacing:-.035em}nav{display:flex;gap:18px;flex-wrap:wrap;margin:16px 0 0}
a,summary{color:#00695d}section{margin:0 0 40px}dl{display:flex;gap:1px;flex-wrap:wrap;background:#c7d4cb;padding:1px}
dl div{flex:1;min-width:115px;background:#fff;padding:12px}dt,th{font:12px/1.5 ui-monospace,monospace}
dd{margin:4px 0 0;font-size:20px;overflow-wrap:anywhere}.scroll{overflow-x:auto}
table{border-collapse:collapse;width:100%;background:#fff}td,th{padding:7px 12px;text-align:left;border-bottom:1px solid #dae1db;white-space:nowrap}
th{background:#e5ece6}td{font:13px/1.5 ui-monospace,monospace}summary{cursor:pointer;font-weight:650;padding:10px 0}
code{overflow-wrap:anywhere}details{margin:12px 0}
aside{padding:15px 20px;background:#e4f3eb;border-left:4px solid #167461;margin:18px 0}
</style><header><h1>RCC Manager</h1><code>""" + esc(reports[0]["source"]) + (
        f"</code><nav>{links}</nav></header><main>{''.join(sections)}</main></html>")
