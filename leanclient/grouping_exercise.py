"""Longer-name compatibility surface for the grouping exercise."""

from .grouping import *  # noqa: F401,F403
from .grouping import main


__all__ = [name for name in globals() if not name.startswith("_")]


if __name__ == "__main__":
    raise SystemExit(main())
