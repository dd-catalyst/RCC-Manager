"""Conservative coordinate-to-rectangle checks using an explicit GDS layer map."""

import json
import math
import re
from pathlib import Path


def attach_geometry(report, layout_path, cell_name, mapping_path, coord_unit):
    try:
        import klayout.db as db
    except ImportError as exc:
        raise ValueError("layout measurements require pip install '.[markers]'") from exc
    spec = json.loads(Path(mapping_path).read_text(encoding="utf-8-sig"))
    if (
        not isinstance(spec, dict)
        or not isinstance(spec.get("layers"), dict)
        or not isinstance(spec.get("vias", {}), dict)
    ):
        raise ValueError("layer map requires layers and optional vias")
    layout = db.Layout()
    layout.read(str(layout_path))
    cell = layout.cell(cell_name)
    if cell is None:
        raise ValueError(f"unknown layout cell {cell_name}")
    indexes = {}
    for name, pair in spec["layers"].items():
        if not isinstance(pair, list) or len(pair) != 2 or any(type(n) is not int or n < 0 for n in pair):
            raise ValueError(f"invalid layer/datatype for {name}")
        indexes[name] = layout.find_layer(*pair)
    for name, plates in spec.get("vias", {}).items():
        if (
            name not in indexes
            or not isinstance(plates, list)
            or len(plates) != 2
            or any(n not in indexes for n in plates)
        ):
            raise ValueError(f"invalid landing layers for {name}")

    def rectangles(name, box):
        index = indexes.get(name)
        if index is None or index < 0:
            return []
        it = cell.begin_shapes_rec_touching(index, box)
        rects = []
        while not it.at_end():
            shape = it.shape()
            if shape.is_box() or shape.is_polygon() or shape.is_path() or shape.is_simple_polygon():
                polygon = shape.polygon.transformed(it.itrans())
                if not polygon.is_box():
                    return []  # Faceted/bent geometry needs a polygon inspection.
                rects.append(polygon.bbox())
            it.next()
        return rects

    def at_point(layer, point):
        query = db.Box(point.x - 1, point.y - 1, point.x + 1, point.y + 1)
        hits = [r for r in rectangles(layer, query) if r.contains(point)]
        return hits[0] if len(hits) == 1 else None

    def measure(row):
        e = row["evidence"]
        tags = dict(re.findall(r"\$(\w+)=([^\s]+)", e.get("annotation", "")))
        points = []
        for key in ("a_xy", "b_xy"):
            if key not in e:
                return {"status": "unresolved", "reason": "missing terminal coordinates"}
            xy = [float(v) for v in e[key].split(",")]
            if len(xy) != 2 or not all(map(math.isfinite, xy)):
                raise ValueError("invalid endpoint coordinates")
            points.append(
                db.DPoint(*(v * (0.001 if coord_unit == "nm" else 1.0) for v in xy)).to_itype(layout.dbu)
            )
        if row["kind"] == "C":
            names = tags.get("layers", "").split("/")
            if len(names) == 2 and names[0] == names[1]:
                a, b = (at_point(n, p) for n, p in zip(names, points))
                if a and b and a != b:
                    dx = min(a.right, b.right) - max(a.left, b.left)
                    dy = min(a.top, b.top) - max(a.bottom, b.bottom)
                    if min(dx, dy) < 0 < max(dx, dy):
                        return dict(
                            status="measured",
                            layer=names[0],
                            edge_gap_um=-min(dx, dy) * layout.dbu,
                            facing_edge_length_um=max(dx, dy) * layout.dbu,
                        )
        else:
            name = tags.get("layer")
            plates = spec.get("vias", {}).get(name)
            if plates:
                a, b = (at_point(n, p) for n, p in zip(plates, points))
                if a and b:
                    landing = a & b
                    if landing.area() > 0:
                        cuts = rectangles(name, landing)
                        if cuts and all((r & landing) == r for r in cuts):
                            return dict(
                                status="measured",
                                layer=name,
                                landing_cuts=len(cuts),
                                landing_area_um2=landing.area() * layout.dbu ** 2,
                            )
        return {
            "status": "unresolved",
            "reason": "no unique supported rectangle measurement with the supplied annotations and layer map",
        }

    for row in report["experiments"]:
        row["layout"] = measure(row)
    report["geometry_source"] = dict(
        file=Path(layout_path).name,
        cell=cell_name,
        coordinate_unit=coord_unit,
        basis="Rectangles at extracted endpoints, including hierarchy. Dimensions refer to the complete shapes.",
    )
