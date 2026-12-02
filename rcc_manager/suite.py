"""CLI bindings for port analysis, matching and extraction QA."""
import json
from pathlib import Path

from . import analysis, matching, quality
from .dspf import read
from .report import html_page, plain


COMMANDS = {
    "group-r": "solve DC resistance between two equipotential sets of contacts",
    "coupling-budget": "attribute inter-net coupling to partners and annotated layer pairs",
    "response": "solve AC transfer, first moment and transient step crossings",
    "device-match": "compare extracted pin access and local loading of two instances",
    "netlist-diff": "compare net, pair, element and extraction context across two DSPFs",
    "audit": "check declared capacitances, resistive islands and single-branch cuts",
}


def register(sub):
    args = {}
    for name, help_text in COMMANDS.items():
        p = sub.add_parser(name, help=help_text)
        p.add_argument("file", type=Path)
        p.add_argument("--html", type=Path)
        p.add_argument("--json", action="store_true")
        if name != "response":
            p.add_argument("--top", type=int, default=25, help="maximum ranked evidence rows")
        args[name] = p
    p = args["group-r"]
    p.add_argument("--source", action="append", required=True)
    p.add_argument("--sink", action="append", required=True)
    p = args["coupling-budget"]
    p.add_argument("victim")
    p.add_argument("--partner")
    p = args["response"]
    p.add_argument("--driver", required=True)
    p.add_argument("--drive-ohm", type=float, required=True)
    p.add_argument("--observe", action="append", required=True)
    p.add_argument("--freq-hz", type=float, action="append", default=[])
    p.add_argument("--stop-ps", type=float)
    p.add_argument(
        "--steps", type=int, default=256, help="coarse steps; integration is repeated at double resolution"
    )
    p.add_argument("--quiet", nargs=2, metavar=("NODE", "OHM"), action="append", default=[])
    p = args["device-match"]
    p.add_argument("left")
    p.add_argument("right")
    p.add_argument(
        "--trials",
        type=int,
        default=0,
        help="halve this many largest incident capacitors per matched pin and re-solve skew",
    )
    p.add_argument("--anchor", nargs=2, metavar=("NET", "NODE"), action="append", default=[])
    p.add_argument("--drive-ohm", type=float)
    p.add_argument("--stop-ps", type=float)
    p = args["netlist-diff"]
    p.add_argument("after", type=Path)
    p.add_argument("--before-context", type=Path)
    p.add_argument("--after-context", type=Path)
    p = args["audit"]
    p.add_argument("--rel-tol", type=float, default=0.001)
    p.add_argument("--abs-ff", type=float, default=0.001)
    p.add_argument(
        "--cc-share",
        type=float,
        choices=(0.0, 0.5, 1.0),
        default=1.0,
        help="fraction of incident inter-net coupling included in a declared net total",
    )
    p.add_argument("--fail-on-findings", action="store_true")


def context(path):
    if path is None:
        return {}
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or any(not isinstance(v, str) or not v for v in data.values()):
        raise ValueError("context must be a JSON object with nonempty string values")
    return data


def run(args):
    c = read(args.file)
    if args.command == "response":
        from .response import response

        report = response(
            c,
            args.driver,
            args.observe,
            args.drive_ohm,
            args.freq_hz,
            args.stop_ps,
            args.steps,
            [(n, float(r)) for n, r in args.quiet],
        )
    elif args.command == "audit":
        report = quality.audit(c, args.top, args.rel_tol, args.abs_ff, args.cc_share)
    elif args.command == "device-match":
        if len(dict(args.anchor)) != len(args.anchor):
            raise ValueError("only one anchor per net")
        report = matching.device_match(
            c, args.left, args.right, dict(args.anchor), args.top, args.drive_ohm, args.stop_ps, args.trials
        )
    elif args.command == "group-r":
        report = matching.group_resistance(c, args.source, args.sink, args.top)
    elif args.command == "coupling-budget":
        report = analysis.coupling_budget(c, args.victim, args.partner, args.top)
    else:
        report = quality.revision(
            c, read(args.after), args.top, context(args.before_context), context(args.after_context)
        )
    if args.html:
        sources = (
            args.file,
            getattr(args, "after", None),
            getattr(args, "before_context", None),
            getattr(args, "after_context", None),
        )
        if args.html.suffix.lower() != ".html" or any(
            p and args.html.exists() and args.html.samefile(p) for p in sources
        ):
            raise ValueError("choose a separate .html report output")
        args.html.parent.mkdir(parents=True, exist_ok=True)
        args.html.write_text(html_page([report]), encoding="utf-8")
        report["artifacts"] = [{"format": "html", "path": str(args.html)}]
    print(json.dumps(report, indent=2, allow_nan=False) if args.json else plain(report))
    return int(getattr(args, "fail_on_findings", False) and bool(report["metrics"].get("findings")))
