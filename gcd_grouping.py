"""Repository-root GCD grouping API compatibility wrapper."""

from leanclient.grouping_course import *  # noqa: F401,F403
from leanclient.grouping_course import main


if __name__ == "__main__":
    raise SystemExit(main())
