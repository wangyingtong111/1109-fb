#-------------------------------------------------------------------------------
# elftools: dwarf/unwind.py
#
# Read-only replay of DWARF call-frame information at a stopped instruction.
#-------------------------------------------------------------------------------
"""Convenience import surface for unwinding replay.

The implementation lives next to the CFI parser in
:mod:`elftools.dwarf.callframe`, so the rule-query API (``CFIEntry.get_decoded``
and the ``CFI_entries`` helpers on ``DWARFInfo``) remains independent and
unchanged. This module simply re-exports the replay entry points for tools that
prefer an explicit ``elftools.dwarf.unwind`` import.
"""

from .callframe import (
    CallFrameReplayer,
    CallFrameReplay,
    FrameContext,
    FrameReplay,
    FrameReplayReport,
    MemorySample,
    MissingRegister,
    MissingSample,
    ReplayStatus,
    ReplayReport,
    SampleMemory,
    SampledMemory,
    STATUS_MISSING_REGISTER,
    STATUS_MISSING_SAMPLE,
    STATUS_NO_UNWIND_RULE,
    STATUS_PARTIAL,
    STATUS_RECOVERED,
    STATUS_UNSUPPORTED,
    StopContext,
    UnsupportedRule,
    UnwindContext,
    UnwindReplay,
    UnwindReplayer,
    UnwindReplayError,
    UnwindReplayReport,
    UnwindReport,
    get_frame_replay,
    get_unwind_replay,
    replay_call_frame,
    replay_frame,
    replay_stop,
    replay_unwind,
    unwind_frame,
    unwind_replay,
)

__all__ = [
    'CallFrameReplayer',
    'CallFrameReplay',
    'FrameContext',
    'FrameReplay',
    'FrameReplayReport',
    'MemorySample',
    'MissingRegister',
    'MissingSample',
    'ReplayReport',
    'ReplayStatus',
    'SampleMemory',
    'SampledMemory',
    'STATUS_MISSING_REGISTER',
    'STATUS_MISSING_SAMPLE',
    'STATUS_NO_UNWIND_RULE',
    'STATUS_PARTIAL',
    'STATUS_RECOVERED',
    'STATUS_UNSUPPORTED',
    'StopContext',
    'UnsupportedRule',
    'UnwindContext',
    'UnwindReplay',
    'UnwindReplayer',
    'UnwindReplayError',
    'UnwindReplayReport',
    'UnwindReport',
    'get_frame_replay',
    'get_unwind_replay',
    'replay_call_frame',
    'replay_frame',
    'replay_stop',
    'replay_unwind',
    'unwind_frame',
    'unwind_replay',
]
