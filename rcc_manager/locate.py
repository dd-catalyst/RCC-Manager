"""Render RCC endpoint markers on the actual layout with KLayout on Linux."""

import base64
from html import escape
from itertools import islice


def locate(layout_path, markers, output, limit):
    try:
        import klayout.db as db
        import klayout.lay as lay
        import klayout.rdb as rdb
    except ImportError as exc:
        raise ValueError("layout inspection requires the markers extra") from exc
    if output.suffix.lower() != ".html" or any(
            path.exists() and output.exists() and output.samefile(path) for path in (markers, layout_path)):
        raise ValueError("choose a separate .html output file")
    report = rdb.ReportDatabase("")
    report.load(str(markers))
    cell = next((c for c in report.each_cell() if c.name() == report.top_cell_name), None)
    if cell is None:
        raise ValueError("expected RCC markers with a named top cell")
    view = lay.LayoutView()
    view.load_layout(str(layout_path), True)
    cv = view.active_cellview()
    target = cv.layout().cell(cell.name())
    if target is None:
        raise ValueError(f"layout cell {cell.name()} is missing")
    view.select_cell(target.cell_index(), view.active_cellview_index)
    view.max_hier()
    width, height = 800, 400
    view.resize(width, height)
    options, panels = [], []
    for item in islice(report.each_item_per_cell(cell.rdb_id()), limit):
        values = list(item.each_value())
        points = [v.text() for v in values if v.is_text()]
        if not points:
            continue
        metadata = [escape(v.string()) for v in values if v.is_string()]
        title = metadata[0] if metadata else "Endpoints"
        xs, ys = [p.x for p in points], [p.y for p in points]
        pad = max(.5, .35 * max(max(xs) - min(xs), max(ys) - min(ys)))
        view.zoom_box(db.DBox(min(xs)-pad, min(ys)-pad, max(xs)+pad, max(ys)+pad))
        box = view.box()
        image = base64.b64encode(view.get_pixels(width, height).to_png_data()).decode("ascii")
        rings, legend = [], []
        for i, p in enumerate(points, 1):
            x = width * (p.x - box.left) / box.width()
            y = height * (box.top - p.y) / box.height()
            rings.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="6" fill="none" stroke="#ffca36" stroke-width="3"/>'
                         f'<text x="{x+9:.2f}" y="{y-6:.2f}" fill="#ffca36" stroke="#111" stroke-width="2" '
                         f'paint-order="stroke" font-size="18">{i}</text>')
            legend.append(f"<li>{escape(p.string)} ({p.x:.7g}, {p.y:.7g}) µm</li>")
        options.append(f"<option>{title}</option>")
        hidden = " hidden" if panels else ""
        panels.append(f'<section{hidden}><h2>{title}</h2><svg role="img" aria-label="Layout endpoints" '
                      f'viewBox="0 0 {width} {height}"><image width="{width}" height="{height}" '
                      f'href="data:image/png;base64,{image}"/>{"".join(rings)}</svg>'
                      f'<ol>{"".join(legend)}</ol><p>{" · ".join(metadata[1:])}</p></section>')
    if not panels:
        raise ValueError("no RCC endpoint markers found for the top cell")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" '
                      'content="width=device-width, initial-scale=1"><title>RCC Manager · Layout</title>'
                      '<style>body{max-width:900px;margin:30px auto;padding:0 16px;font:16px/1.5 Inter,Arial,sans-serif;'
                      'color:#193531;background:#f6f7f3}svg{width:100%;background:#222}select{font:inherit;max-width:100%}'
                      'h1,h2{line-height:1.15}ol{font-family:monospace}</style><h1>RCC Manager</h1>'
                      f'<p>{escape(layout_path.name)} · {escape(cell.name())}</p><label>Finding <select>'
                      + ''.join(options) + '</select></label>' + ''.join(panels)
                      + '<script>const s=document.querySelector("select");s.onchange=()=>'
                      'document.querySelectorAll("section").forEach((p,i)=>p.hidden=i!==s.selectedIndex);</script></html>',
                      encoding="utf-8")
    return {"schema_version": 1, "cell": cell.name(), "findings": len(panels),
            "artifacts": [{"format": "html", "path": str(output)}]}
