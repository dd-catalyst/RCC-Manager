"""Run the public CLI on three synthetic fixtures and assemble a portable review."""
import argparse
import json
import subprocess
import sys
from pathlib import Path

from rcc_manager.report import html_page


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    out = parser.parse_args().out
    examples = Path(__file__).resolve().parents[1]
    pair = str(examples / "input_pair.dspf")
    before = str(examples / "clock_lane/before.dspf")
    after = str(examples / "clock_lane/balanced.dspf")
    contacts = str(examples / "parasitic_review/contacts.dspf")
    commands = [
        ["device-match", pair, "M1", "M2", "--drive-ohm", "100", "--stop-ps", "50", "--trials", "6"],
        ["coupling-budget", before, "P", "--partner", "K"],
        [
            "response",
            before,
            "--driver",
            "P",
            "--observe",
            "P_RX",
            "--drive-ohm",
            "100",
            "--stop-ps",
            "50",
            "--steps",
            "2048",
            "--freq-hz",
            "1e9",
            "--freq-hz",
            "1e10",
            "--freq-hz",
            "1e11",
        ],
        ["group-r", contacts, "--source", "S1", "--source", "S2", "--sink", "D"],
        ["netlist-diff", before, after],
        ["audit", before, "--fail-on-findings"],
    ]
    reports = []
    for args in commands:
        command = [sys.executable, "-m", "rcc_manager", *args, "--json"]
        reports.append(json.loads(subprocess.check_output(command)))
    out.mkdir(parents=True, exist_ok=True)
    (out / "review.json").write_text(json.dumps(reports, indent=2, allow_nan=False), encoding="utf-8")
    (out / "review.html").write_text(html_page(reports), encoding="utf-8")
    print(out / "review.html")


if __name__ == "__main__":
    main()
