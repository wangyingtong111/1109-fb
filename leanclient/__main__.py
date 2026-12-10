"""Module entry point for the LeanClient grouping course.

Examples::

    python -m leanclient confirm
    python -m leanclient eval 24 18 --full
    python -m leanclient batch --count 300 --records-out records.json
"""

from .grouping_course import main


if __name__ == "__main__":
    raise SystemExit(main())
