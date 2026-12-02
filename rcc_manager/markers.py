"""Write ranked DSPF findings to KLayout's marker database, in micrometres."""

from math import isfinite
from pathlib import Path
from tempfile import TemporaryDirectory


def write_markers(circuit, rows, category, cell_name, unit, output, layout_path=None):
    try:
        import klayout.db as db
        import klayout.rdb as rdb
    except ImportError as exc:
        raise ValueError("marker export requires KLayout: python -m pip install '.[markers]'") from exc

    scale = {"um": 1., "nm": .001}[unit]
    layout_labels = {}
    if layout_path:
        layout = db.Layout()
        try:
            layout.read(str(layout_path))
        except RuntimeError as exc:
            raise ValueError(f"cannot read layout {layout_path}: {exc}") from exc
        source_cell = layout.cell(cell_name)
        if source_cell is None:
            raise ValueError(f"cell {cell_name!r} not found in {layout_path}")
        wanted = {row[key] for row in rows for key in ("a", "b")} - circuit.coords.keys()
        for layer in layout.layer_indexes():
            for shape in source_cell.shapes(layer).each():
                if shape.is_text() and shape.text.string in wanted:
                    label = shape.text
                    point = (label.x * layout.dbu, label.y * layout.dbu)
                    layout_labels.setdefault(label.string, set()).add(point)
    report = rdb.ReportDatabase("RCC Manager")
    report.description = f"{category} from {circuit.source}"
    report.top_cell_name = cell_name
    cell = report.create_cell(cell_name)
    group = report.create_category(category)
    skipped = 0
    for row in rows:
        located = {}
        for node in dict.fromkeys((row["a"], row["b"])):
            if node in circuit.coords:
                x, y = (float(v) * scale for v in circuit.coords[node])
                located[node] = (x, y, "DSPF coordinate")
            elif len(layout_labels.get(node, ())) == 1:
                x, y = next(iter(layout_labels[node]))
                located[node] = (x, y, "layout label")
        if not located:
            skipped += 1
            continue
        item = report.create_item(cell.rdb_id(), group.rdb_id())
        item.add_value(f"{row['element']} | {circuit.source}:{row['line']}")
        item.add_value(f"{row['a']} / {row['b']}")
        if "fF" in row:
            item.add_value(f"{row['kind']}  {row['fF']:.7g} fF")
        else:
            item.add_value(f"{row['ohm']:.7g} ohm | {row['share_pct']:.7g}% of effective R")
        for node, (x, y, origin) in located.items():
            if not isfinite(x) or not isfinite(y):
                raise ValueError(f"invalid layout coordinate for {node}")
            item.add_value(db.DText(node, x, y))
            item.add_value(f"{node}: {origin}")
    count = report.num_items()
    if not count:
        raise ValueError("no ranked elements with endpoint coordinates to export")
    output.parent.mkdir(parents=True, exist_ok=True)
    # A failed native serializer must leave any earlier report intact.
    with TemporaryDirectory(dir=output.parent) as folder:
        temp = Path(folder) / "markers.lyrdb"
        try:
            report.save(str(temp))
        except RuntimeError as exc:
            raise ValueError(f"KLayout could not write markers: {exc}") from exc
        temp.replace(output)
    return count, skipped
