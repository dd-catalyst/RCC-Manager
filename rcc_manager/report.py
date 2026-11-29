"""Local text and self-contained HTML presentations of analysis results."""

from html import escape


def display(value):
    if isinstance(value, float):
        return f"{value:.7g}"
    return "—" if value is None else str(value)


def columns(rows):
    return list(dict.fromkeys(key for row in rows for key in row))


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
            tables.append(f"<details open><summary>{esc(title)}</summary>{table}</details>")
        sections.append(f"<section id='s{i}'><h2>{esc(report['analysis'])}</h2><dl>{cards}</dl>"
                        + "".join(tables) + "</section>")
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
</style><header><h1>RCC Manager</h1><code>""" + esc(reports[0]["source"]) + (
        f"</code><nav>{links}</nav></header><main>{''.join(sections)}</main></html>")
