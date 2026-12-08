"""Compare two JSON reports produced by ``examples/ex25.py --metrics``."""

from __future__ import print_function

import argparse
import json
import sys


def compare(path_a, path_b):
    with open(path_a, "r", encoding="utf-8") as handle:
        before = json.load(handle)
    with open(path_b, "r", encoding="utf-8") as handle:
        after = json.load(handle)
    keys = ("main", "edge_x", "edge_y", "corner", "edge")
    result = {}
    for key in keys:
        a = before["probes"][key]["rel_l2"]
        b = after["probes"][key]["rel_l2"]
        result[key] = {"before": a, "after": b,
                       "delta": b - a,
                       "ratio": (b / a) if a else None}
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before")
    parser.add_argument("after")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    result = compare(args.before, args.after)
    if args.json:
        print(json.dumps(result, sort_keys=True))
    else:
        for key, value in result.items():
            ratio = "n/a" if value["ratio"] is None else "%#.8g" % value["ratio"]
            print("%-8s before=%#.8g after=%#.8g delta=%#.8g ratio=%s" %
                  (key, value["before"], value["after"], value["delta"],
                   ratio))
    return 0


if __name__ == "__main__":
    sys.exit(main())
