"""Minimal VCD parser used by the generated-Verilog replay checker."""


def parse_vcd(path):
    """Parse a VCD file into (signals, timeline).

    ``signals`` maps a hierarchical name to its VCD identifier.  ``timeline``
    is a list of (time, {identifier: value}) entries in time order, where each
    value is an integer (``x``/``z`` are reported as None so callers can flag
    them explicitly).
    """
    identifiers = {}
    current_scope = []
    with open(path, "r") as f:
        lines = f.read().splitlines()

    i = 0
    in_header = True
    while i < len(lines):
        line = lines[i].strip()
        if line.startswith("$scope"):
            parts = line.split()
            current_scope.append(parts[2])
        elif line.startswith("$upscope"):
            current_scope.pop()
        elif line.startswith("$var"):
            parts = line.split()
            # $var wire width ident name [msb:lsb] $end
            width = int(parts[2])
            ident = parts[3]
            name = parts[4]
            identifiers[ident] = dict(name=name, width=width,
                                      scope=tuple(current_scope))
        elif line.startswith("$enddefinitions"):
            in_header = False
            i += 1
            break
        i += 1

    timeline = []
    current = {}
    time = 0
    for raw in lines[i:]:
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            time = int(line[1:])
            timeline.append((time, dict(current)))
        elif line.startswith(("b", "B")):
            payload, ident = line[1:].split()
            ident = ident.strip()
            if any(ch in "xzXZ" for ch in payload):
                current[ident] = None
            else:
                current[ident] = int(payload, 2)
        elif line[0] in "01xzXZ":
            value_char, ident = line[0], line[1:].strip()
            current[ident] = None if value_char in "xzXZ" else int(value_char)
    return identifiers, timeline


def signal_series(identifiers, timeline, name):
    """Return the value of ``name`` at every VCD time slot."""
    ident = next(ident for ident, meta in identifiers.items()
                 if meta["name"] == name)
    last = 0
    series = []
    for _, state in timeline:
        if ident in state:
            last = state[ident]
        series.append(last)
    return series
