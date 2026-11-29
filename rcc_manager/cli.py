import argparse
import json
import sys
from pathlib import Path

from . import analysis
from .dspf import read
from .report import html_page, plain


def main(argv=None):
    parser = argparse.ArgumentParser(prog="rcc-manager", description="Trace flat DSPF parasitics to source lines.")
    sub = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (("summary", "rank nets and coupled pairs"), ("net", "inspect one net"),
                            ("compare", "compare two matched nets"), ("resistance", "solve point-to-point DC resistance"),
                            ("report", "write an offline HTML report")):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("file", type=Path)
        p.add_argument("--top", type=int, default=25, help="maximum rows per ranked table (default 25)")
        if name != "report":
            p.add_argument("--json", action="store_true", help="emit machine-readable output")
        if name == "net":
            p.add_argument("net")
        if name in ("compare", "resistance"):
            p.add_argument("left")
            p.add_argument("right")
        if name == "report":
            p.add_argument("-o", "--output", type=Path, required=True)
            p.add_argument("--net", action="append", default=[])
            p.add_argument("--compare", nargs=2, metavar=("LEFT", "RIGHT"))
            p.add_argument("--between", nargs=2, metavar=("SOURCE", "SINK"))
    args = parser.parse_args(argv)
    if args.top < 1:
        parser.error("--top must be positive")
    try:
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
        print(json.dumps(report, indent=2, allow_nan=False) if args.json else plain(report))
        return 0
    except (ValueError, OSError, EOFError) as exc:
        print(f"rcc-manager: {exc}", file=sys.stderr)
        return 2
