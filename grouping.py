"""Repository-root compatibility entry for ``python grouping.py``."""

from leanclient.grouping import *  # noqa: F401,F403
from leanclient.grouping import main


if __name__ == "__main__":
    raise SystemExit(main())
