import argparse
import json
import sys
from pathlib import Path

from . import analysis, backends, diagnose, suite
from .dspf import read
from .markers import write_markers
from .locate import locate
from .report import html_page, plain
from .verify import verify


def main(argv=None):
    parser = argparse.ArgumentParser(prog="rcc-manager", description="Inspect parasitic networks and locate findings on layout.")
    sub = parser.add_subparsers(dest="command", required=True)
    suite.register(sub)
    discovery = sub.add_parser("backends", help="discover server backends and commands")
    discovery.add_argument("--json", action="store_true")
    eco = sub.add_parser("eco", help="rank local layout edits and check a revised DSPF against electrical budgets")
    eco.add_argument("file", type=Path)
    eco.add_argument("--brief", type=Path, required=True)
    eco.add_argument("--after", type=Path, help="independently supplied revised DSPF")
    eco.add_argument("--top", type=int, default=3, help="maximum trials per element type")
    eco.add_argument("--reduction", type=float, default=.5, help="fraction removed in each single-element trial")
    eco.add_argument("--html", type=Path)
    eco.add_argument("--layout", type=Path, help="baseline layout for geometry inspection")
    eco.add_argument("--layer-map", type=Path, help="JSON layer/datatype and via landing definitions")
    eco.add_argument("--cell")
    eco.add_argument("--coord-unit",choices=("nm","um"))
    eco.add_argument("--json", action="store_true")
    screen = sub.add_parser("diagnose", help="screen clock-to-signal coupling and differential imbalance")
    screen.add_argument("file", type=Path, help="DSPF or complete rcc.coupling-inventory.v1 JSON")
    screen.add_argument("--roles", type=Path, help="JSON design intent with exact net names")
    screen.add_argument("--min-ff", type=float, default=.25)
    screen.add_argument("--min-pct", type=float, default=2.)
    screen.add_argument("--large-ff", type=float, default=5.)
    screen.add_argument("--top", type=int, default=15)
    screen.add_argument("--swing-v", type=float, help="clock swing for optional lumped edge scenario")
    screen.add_argument("--edge-ps", type=float, help="linear ramp duration in ps")
    screen.add_argument("--rdrive-ohm", action="append", type=float, help="quiet victim drive resistance; repeat to compare")
    screen.add_argument("--extra-load-ff", type=float, default=0., help="additional victim capacitance in the edge scenario")
    screen.add_argument("--html", type=Path, help="also save a standalone diagnostic report")
    screen.add_argument("--json", action="store_true")
    experiment = sub.add_parser("clock-probe", help="compare a distributed victim RC transient with selected coupling sources held quiet")
    experiment.add_argument("file",type=Path)
    experiment.add_argument("clock")
    experiment.add_argument("victim")
    experiment.add_argument("--driver",required=True)
    experiment.add_argument("--observe",action="append",required=True)
    experiment.add_argument("--swing-v",type=float,required=True)
    experiment.add_argument("--edge-ps",type=float,required=True)
    experiment.add_argument("--rdrive-ohm",type=float,action="append",required=True)
    experiment.add_argument("--hold-top",type=int,default=3)
    experiment.add_argument("--json",action="store_true")
    viewer = sub.add_parser("locate", help="render endpoint markers on GDS/OASIS as interactive offline HTML")
    viewer.add_argument("layout", type=Path)
    viewer.add_argument("markers", type=Path)
    viewer.add_argument("-o", "--output", type=Path, required=True)
    viewer.add_argument("--top", type=int, default=25)
    viewer.add_argument("--json", action="store_true")
    checks = sub.add_parser("verify", help="replay project cases or run the portable four-backend checks")
    checks.add_argument("fixtures", type=Path, help="project directory with cases.json, or the reference examples directory")
    checks.add_argument("--json", action="store_true")
    for name, help_text in (("summary", "rank nets and coupled pairs"), ("net", "inspect one net"),
                            ("compare", "compare two matched nets"), ("resistance", "solve point-to-point DC resistance"),
                            ("report", "write an offline HTML report"), ("spef", "inspect an OpenTimer SPEF inventory"),
                            ("layers", "analyze a DSPF victim/partner layer pair with dspf-parse")):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("file", type=Path)
        p.add_argument("--top", type=int, default=25, help="maximum rows per ranked table (default 25)")
        p.add_argument("--json", action="store_true", help="emit machine-readable output")
        if name == "net":
            p.add_argument("net")
        if name in ("compare", "resistance", "layers"):
            p.add_argument("left")
            p.add_argument("right")
        if name in ("net", "resistance"):
            p.add_argument("--markers", type=Path, metavar="FILE.lyrdb", help="export ranked elements to KLayout")
            p.add_argument("--cell", help="layout cell containing the DSPF coordinates")
            p.add_argument("--layout", type=Path, help="resolve missing endpoint positions from unique cell labels in GDS/OASIS")
            p.add_argument("--coord-unit", choices=("um", "nm"), help="unit of DSPF coordinates")
        if name == "report":
            p.add_argument("-o", "--output", type=Path, required=True)
            p.add_argument("--net", action="append", default=[])
            p.add_argument("--compare", nargs=2, metavar=("LEFT", "RIGHT"))
            p.add_argument("--between", nargs=2, metavar=("SOURCE", "SINK"))
    args = parser.parse_args(argv)
    if args.command == "verify":
        try:
            result = verify(args.fixtures)
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            print(json.dumps({"schema_version": 1, "error": str(exc)}) if args.json else str(exc), file=sys.stderr)
            return 2
        if args.json:
            print(json.dumps(result, indent=2, allow_nan=False))
        else:
            for check in result["checks"]:
                print(f"{check['backend']}: {check['status']}  {check['evidence']}")
        return 0 if result["passed"] else 1
    if args.command == "backends":
        info = backends.inventory()
        if args.json:
            print(json.dumps(info, indent=2))
        else:
            for row in info["backends"]:
                print(f"{row['backend']}: {row['command']} ({'installed' if row['installed'] else 'missing'})")
        return 0
    if getattr(args,"top",1) < 1:
        parser.error("--top must be positive")
    if args.command in ("net", "resistance") and any((args.markers, args.cell, args.coord_unit, args.layout)):
        if not all((args.markers, args.cell, args.coord_unit)):
            parser.error("--markers, --cell and --coord-unit must be used together")
    try:
        if args.command in suite.COMMANDS:
            return suite.run(args)
        if args.command == "eco":
            from .eco import review
            from .eco_report import page, text_review
            result = review(args.file,args.brief,args.after,args.top,args.reduction)
            geometry = (args.layout,args.cell,args.layer_map,args.coord_unit)
            if any(geometry):
                if not all(geometry):
                    raise ValueError("supply --layout, --cell, --layer-map and --coord-unit together")
                from .eco_layout import attach_geometry
                attach_geometry(result,*geometry)
            if args.html:
                inputs = (args.file,args.brief,args.after,args.layout,args.layer_map)
                if args.html.suffix.lower() != ".html" or any(p and args.html.exists() and args.html.samefile(p) for p in inputs):
                    raise ValueError("choose a separate .html output")
                args.html.parent.mkdir(parents=True,exist_ok=True)
                args.html.write_text(page(result),encoding="utf-8")
            print(json.dumps(result,indent=2,allow_nan=False) if args.json else text_review(result))
            return 0
        if args.command == "clock-probe":
            from .clock_probe import probe
            result = probe(read(args.file),args.clock,args.victim,args.driver,args.observe,
                           args.swing_v,args.edge_ps,args.rdrive_ohm,args.hold_top)
            if args.json:
                print(json.dumps(result,indent=2,allow_nan=False))
            else:
                for row in result["drive_cases"]:
                    print(f"{row['rdrive_ohm']:g} ohm  {row['receiver']}  {row['peak_mV']:.5g} -> {row['remaining_peak_mV']:.5g} mV")
            return 0
        if args.command == "diagnose":
            profile = json.loads(args.roles.read_text(encoding="utf-8-sig")) if args.roles else {}
            result = diagnose.screen(*diagnose.load_inventory(args.file), profile,
                                     args.min_ff, args.min_pct, args.large_ff, args.top)
            if any(v is not None for v in (args.swing_v,args.edge_ps,args.rdrive_ohm)) or args.extra_load_ff:
                if any(v is None for v in (args.swing_v,args.edge_ps,args.rdrive_ohm)):
                    raise ValueError("supply --swing-v, --edge-ps and --rdrive-ohm together")
                diagnose.add_edge_scenario(result,args.swing_v,args.edge_ps,args.rdrive_ohm,args.extra_load_ff)
            if args.html:
                from .diagnostic_html import diagnostic_html
                inputs = [p for p in (args.file,args.roles) if p is not None]
                if args.html.suffix.lower() != ".html" or any(args.html.exists() and args.html.samefile(p) for p in inputs):
                    raise ValueError("choose a separate .html output")
                args.html.parent.mkdir(parents=True,exist_ok=True)
                args.html.write_text(diagnostic_html(result),encoding="utf-8")
            print(json.dumps(result, indent=2, allow_nan=False) if args.json else diagnose.text_report(result))
            return 0
        if args.command == "locate":
            result = locate(args.layout, args.markers, args.output, args.top)
            print(json.dumps(result, indent=2) if args.json else str(args.output))
            return 0
        if args.command in ("spef", "layers"):
            if args.command == "spef":
                result = backends.spef(args.file, args.top)
            else:
                result = backends.layers(args.file, args.left, args.right, args.top)
            print(json.dumps(result, indent=2, allow_nan=False) if args.json else plain(result))
            return 0
        circuit = read(args.file)
        if args.command == "report":
            if args.output.resolve() == args.file.resolve() or (
                    args.output.exists() and args.output.samefile(args.file)):
                raise ValueError("report output must differ from the input file")
            reports = [analysis.summary(circuit, args.top)]
            reports.extend(analysis.inspect_net(circuit, net, args.top) for net in args.net)
            if args.compare:
                reports.append(analysis.compare(circuit, *args.compare, args.top))
            if args.between:
                reports.append(analysis.resistance(circuit, *args.between, args.top))
            page = html_page(reports)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(page, encoding="utf-8")
            if args.json:
                print(json.dumps({"schema_version": 1, "source": circuit.source, "artifacts": [
                    {"format": "html", "path": str(args.output)}]}))
            else:
                print(args.output)
            return 0
        if args.command == "summary":
            report = analysis.summary(circuit, args.top)
        elif args.command == "net":
            report = analysis.inspect_net(circuit, args.net, args.top)
        elif args.command == "compare":
            report = analysis.compare(circuit, args.left, args.right, args.top)
        else:
            report = analysis.resistance(circuit, args.left, args.right, args.top)
        if getattr(args, "markers", None):
            if args.markers.suffix.lower() != ".lyrdb":
                raise ValueError("marker output must use the .lyrdb extension")
            if args.markers.exists() and args.markers.samefile(args.file):
                raise ValueError("marker output must differ from the input file")
            if args.layout and args.markers.exists() and args.markers.samefile(args.layout):
                raise ValueError("marker output must differ from the input layout")
            category = "Capacitors by value" if args.command == "net" else "Resistor contributions under 1 A"
            count, skipped = write_markers(circuit, report["tables"][category], category,
                                           args.cell, args.coord_unit, args.markers, args.layout)
            report["artifacts"] = [{"format": "lyrdb", "path": str(args.markers),
                                    "markers": count, "skipped_no_coordinates": skipped}]
            print(f"{args.markers}: {count} markers, {skipped} rows without coordinates", file=sys.stderr)
        report["schema_version"] = 1
        print(json.dumps(report, indent=2, allow_nan=False) if args.json else plain(report))
        return 0
    except (ValueError, OSError, EOFError, RuntimeError) as exc:
        if getattr(args, "json", False):
            print(json.dumps({"schema_version": 1, "error": str(exc), "command": args.command}), file=sys.stderr)
        else:
            print(f"rcc-manager: {exc}", file=sys.stderr)
        return 2
