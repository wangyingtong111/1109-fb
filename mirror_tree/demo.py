"""Runnable walkthrough: replay, mirror correspondence, and divergence."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from mirror_tree import (  # noqa: E402
    Candidate,
    Leaf,
    LEFT,
    Node,
    RIGHT,
    check_correspondence,
    diagnose,
    lookup,
    mirror,
    replay,
    replay_collected,
    reverse_route,
)


def main() -> None:
    zero_tree = Node(Leaf(0), Leaf(7))
    two_level = Node(Node(Leaf(1), Leaf(2)), Leaf(3))

    print("== zero vs missing: option-shaped reads ==")
    print("legal zero sample :", lookup(zero_tree, [LEFT]))
    print("route past leaf   :", lookup(zero_tree, [LEFT, LEFT]))

    print("\n== lazy replay marks branch and target ==")
    report = replay_collected(two_level, [LEFT, RIGHT], target="original")
    print(report.render())
    print("streaming a deep route only visits its own edges:")
    deep = Node(Node(Node(Leaf(0), Leaf(0)), Leaf(0)), Leaf(0))
    print(" steps:", len(list(replay(deep, [LEFT, LEFT, LEFT]))))

    print("\n== exact original/mirror correspondence ==")
    route = [LEFT, RIGHT]
    print("original read      :", lookup(two_level, route))
    print("mirror route       :", [d.value for d in reverse_route(route)])
    print("mirror read        :",
          lookup(mirror(two_level), reverse_route(route)))

    print("\n== candidates: confirmed targets pass, others do not ==")
    failures = check_correspondence([
        Candidate("legal-2", two_level, (LEFT, RIGHT), 2),
        Candidate("past-leaf", two_level, (RIGHT, LEFT), 3),  # actually None
    ])
    for failure in failures:
        print(" FAIL", failure)
    print(" all closed:", not failures)

    print("\n== first divergence of a partially swapped route ==")
    print(" ", diagnose(two_level, [RIGHT, LEFT]).render())
    print(" ", diagnose(two_level, [LEFT]).render())


if __name__ == "__main__":
    main()
