#!/usr/bin/env python
"""Compatibility entry point for :mod:`runtime_report`."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from runtime_report import main  # noqa: E402


if __name__ == '__main__':
    sys.exit(main())

