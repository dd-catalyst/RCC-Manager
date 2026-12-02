"""Reader for flat, numeric, two-terminal DSPF parasitics."""

import gzip
import math
import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Element:
    name: str
    a: str
    b: str
    value: float
    line: int
    net: str
    annotation: str


@dataclass
class Circuit:
    source: str
    owners: dict = field(default_factory=dict)
    coords: dict = field(default_factory=dict)
    nets: dict = field(default_factory=dict)
    ground: set = field(default_factory=lambda: {"0"})
    resistors: list = field(default_factory=list)
    capacitors: list = field(default_factory=list)
    ports: dict = field(default_factory=dict)
    pins: dict = field(default_factory=dict)
    declared_cap: dict = field(default_factory=dict)
    metadata: dict = field(default_factory=dict)
    layers: dict = field(default_factory=dict)


NUMBER = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
SCALE = {"": 1, "t": 1e12, "g": 1e9, "meg": 1e6, "k": 1e3,
         "m": 1e-3, "u": 1e-6, "n": 1e-9, "p": 1e-12, "f": 1e-15, "a": 1e-18}


def magnitude(token, kind, line):
    match = re.fullmatch(f"({NUMBER})([A-Za-z]*)", token)
    if match:
        suffix = match[2].lower()
        if kind == "R":
            suffix = suffix.removesuffix("ohm")
        elif len(suffix) > 1:
            suffix = suffix.removesuffix("f")
        if suffix in SCALE:
            value = float(match[1]) * SCALE[suffix]
            if math.isfinite(value) and value >= 0:
                return value
    raise ValueError(f"line {line}: unsupported {kind} value {token!r}")


def logical_lines(stream):
    start, parts = 0, []
    for line, raw in enumerate(stream, 1):
        raw = raw.strip()
        if not raw:
            continue
        if raw.startswith("+"):
            if not parts:
                raise ValueError(f"line {line}: continuation without a statement")
            parts.append(raw[1:].strip())
        elif raw.startswith("*+") and parts and parts[0].startswith("*|"):
            # DSPF metadata remains a SPICE comment on continuation lines.
            parts.append(raw[2:].strip())
        else:
            if parts:
                yield start, " ".join(parts)
            start, parts = line, [raw]
    if parts:
        yield start, " ".join(parts)


def parse(stream, source="<stream>"):
    circuit = Circuit(source)
    net = None
    subckt_seen = ended = instance_section = False
    names = set()
    in_layer_map = False

    def claim(node, owner, line):
        prior = circuit.owners.setdefault(node, owner)
        if prior != owner:
            raise ValueError(f"line {line}: node {node} belongs to both {prior} and {owner}")

    for line, raw in logical_lines(stream):
        parts = raw.split()
        head = parts[0].upper()
        if head == "*LAYER_MAP":
            in_layer_map = True
            continue
        if in_layer_map:
            layer = re.fullmatch(r"\*\s*(\d+)\s+(\S+)", raw)
            if layer:
                index, name = layer.groups()
                if circuit.layers.setdefault(index, name) != name:
                    raise ValueError(f"line {line}: conflicting layer map for {index}")
                continue
            in_layer_map = False
        if head == ".SUBCKT":
            if subckt_seen or circuit.nets or ended:
                raise ValueError(f"line {line}: only one flat subcircuit is supported")
            subckt_seen = True
        elif head in (".ENDS", ".END"):
            ended = True
        elif re.match(r"^\*\s*instance\s+section\b", raw, re.I):
            instance_section = True
        elif ended or instance_section:
            if head == "*|NET":
                raise ValueError(f"line {line}: unexpected net after end of parasitic section")
            continue
        elif head in ("*|DESIGN", "*|VENDOR", "*|PROGRAM", "*|VERSION", "*|DSPF"):
            circuit.metadata[head[2:].lower()] = raw[len(parts[0]):].strip().strip('"')
        elif head in ("*|GROUND_NET", "*GROUND_NET") and len(parts) == 2:
            circuit.ground.add(parts[1])
        elif head == "*|NET":
            if len(parts) < 2 or parts[1] in circuit.nets:
                raise ValueError(f"line {line}: missing or duplicate net name")
            net = parts[1]
            circuit.nets[net] = line
            if len(parts) >= 3:
                circuit.declared_cap[net] = parts[2]
            claim(net, net, line)
        elif re.match(r"^\*\|[PSI](?=\s|\()", raw, re.I):
            groups = re.findall(r"\(([^()]*)\)", raw)
            if net is None or not groups:
                raise ValueError(f"line {line}: invalid node declaration")
            for group in groups:
                fields = group.split()
                if not fields:
                    raise ValueError(f"line {line}: missing node name")
                claim(fields[0], net, line)
                if raw[2].upper()=="P":
                    circuit.ports[fields[0]] = line
                elif raw[2].upper()=="I" and len(fields)>=3:
                    circuit.pins[fields[0]] = (fields[1],fields[2],line)
                min_fields = {"S": 3, "I": 7, "P": 5}[raw[2].upper()]
                if len(fields) >= min_fields and all(re.fullmatch(NUMBER, t) for t in fields[-2:]):
                    circuit.coords[fields[0]] = tuple(fields[-2:])
        elif head.startswith(("R", "C")):
            if net is None or len(parts) < 4:
                raise ValueError(f"line {line}: expected element name, two nodes and value inside *|NET")
            if head in names:
                raise ValueError(f"line {line}: duplicate element {parts[0]}")
            names.add(head)
            annotation = " ".join(parts[4:])
            if annotation and not annotation.startswith(("$", "//", ";", "*")):
                raise ValueError(f"line {line}: unsupported element modifier {annotation!r}")
            element = Element(parts[0], parts[1], parts[2], magnitude(parts[3], head[0], line),
                              line, net, annotation)
            if head.startswith("R"):
                claim(element.a, net, line)
                claim(element.b, net, line)
                circuit.resistors.append(element)
            else:
                circuit.capacitors.append(element)
        elif not raw.startswith("*"):
            raise ValueError(f"line {line}: unsupported statement {parts[0]} in parasitic section")

    if not circuit.nets:
        raise ValueError("no *|NET sections found in DSPF")
    for cap in circuit.capacitors:
        for node in (cap.a, cap.b):
            if node not in circuit.owners and node not in circuit.ground:
                raise ValueError(f"line {cap.line}: undeclared capacitor endpoint {node}")
    return circuit


def read(path):
    path = Path(path)
    opener = gzip.open if path.suffix.lower() == ".gz" else open
    with opener(path, "rt", encoding="utf-8-sig") as stream:
        return parse(stream, path.name)
