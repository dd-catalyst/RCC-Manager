"""Generate the public tutorial from dimensions in micrometres and a toy RC model."""

import argparse
from pathlib import Path

CASES = {"before": (1.5, 1), "overcorrected": (6.5, 4), "balanced": (4.0, 4)}


def build(clock_y, positive_cuts):
    # x/y rectangles are also used by the optional GDS writer.
    shapes = [(2, (0, clock_y - 0.5, 48, clock_y + 0.5))]
    blocks = []
    clock_total = 4.0
    for net, y, cuts in (("P", 0.0, positive_cuts), ("N", 8.0, 4)):
        gap = abs(clock_y - y) - 1
        cc = 0.25 * 16 / gap
        clock_total += 3 * cc
        rows = [f"*|NET {net} {(13+3*cc):.12g}f", f"*|P ({net} I 0 0 {y:g})"]
        last = net
        for i in range(1, 4):
            x = 16 * i
            node = f"{net}:{i}"
            rows.extend(
                [
                    f"*|S ({node} {x} {y:g})",
                    f"R_{net}{i} {last} {node} 1.92 $layer=M2",
                    f"C_{net}G{i} {node} 0 3f",
                    f"C_{net}K{i} {node} K:{i} {cc:.12g}f $layers=M2/M2 $gap_um={gap:g} $run_um=16",
                ]
            )
            last = node
        rows.extend(
            [
                f"*|S ({net}:landing 48 {y:g})",
                f"*|P ({net}_RX O 0 52 {y:g})",
                f"R_{net}V {last} {net}:landing {8/cuts:g} $layer=VIA2 $kind=via $cuts={cuts}",
                f"R_{net}4 {net}:landing {net}_RX 0.48 $layer=M3",
                f"C_{net}G4 {net}_RX 0 4f",
            ]
        )
        blocks.extend(rows)
        shapes.extend([(2, (0, y - 0.5, 48.5, y + 0.5)), (3, (47.5, y - 0.5, 52, y + 0.5))])
        offsets = [(0.0, 0.0)] if cuts == 1 else [(a, b) for a in (-0.16, 0.16) for b in (-0.16, 0.16)]
        for dx, dy in offsets:
            shapes.append((20, (48 + dx - 0.09, y + dy - 0.09, 48 + dx + 0.09, y + dy + 0.09)))
    blocks.extend([f"*|NET K {clock_total:.12g}f", f"*|P (K I 0 0 {clock_y:g})", "C_KG K 0 4f"])
    for i in range(1, 4):
        last = "K" if i == 1 else f"K:{i-1}"
        blocks.extend([f"*|S (K:{i} {16*i} {clock_y:g})", f"R_K{i} {last} K:{i} 1.92 $layer=M2"])
    return (
        "\n".join(
            [
                "*|DSPF 1.0",
                "* Synthetic teaching model. All coordinates are micrometres.",
                ".SUBCKT clock_lane P N K P_RX N_RX",
                "*|GROUND_NET 0",
                *blocks,
                ".ENDS",
                "",
            ]
        ),
        shapes,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path(__file__).parent)
    parser.add_argument("--gds", action="store_true", help="also write matching layouts with KLayout")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    for name, (clock_y, cuts) in CASES.items():
        text, shapes = build(clock_y, cuts)
        (args.out / f"{name}.dspf").write_text(text, encoding="utf-8")
        if args.gds:
            import klayout.db as db

            layout = db.Layout()
            layout.dbu = 0.001
            cell = layout.create_cell("clock_lane")
            for layer, rect in shapes:
                cell.shapes(layout.layer(layer, 0)).insert(db.DBox(*rect).to_itype(layout.dbu))
            options = db.SaveLayoutOptions()
            options.gds2_write_timestamps = False
            layout.write(str(args.out / f"{name}.gds"), options)


if __name__ == "__main__":
    main()
