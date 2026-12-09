"""Compatibility entry point for :mod:`pygdbmi.multiplexer`."""

from pygdbmi.multiplexer import *  # noqa: F401,F403
from pygdbmi.multiplexer import MIDispatcher, MIMultiplexer, MIRouter


__all__ = [
    "MIRouter",
    "MIDispatcher",
    "MIMultiplexer",
]
