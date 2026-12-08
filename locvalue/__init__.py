#-------------------------------------------------------------------------------
# locvalue: evidence-aware reconstruction of DWARF-described objects from a
# single debugger stop snapshot.
#
# The package maps a variable's DWARF location description (register / stack /
# implicit pieces, optionally split with DW_OP_piece and DW_OP_bit_piece) onto
# the register and memory values captured at one stop. Every byte and bit that
# is reported can be traced back either to a concrete register read or to a
# concrete memory read, so callers can distinguish what is provably present
# from what is missing and why.
#
# This code is in the public domain.
#-------------------------------------------------------------------------------
from .coverage import (
    ObservedByte,
    PieceEvidence,
    ResolvedPiece,
    coverage_from_bytes,
)
from .engine import (
    DictSnapshot,
    LimitExceeded,
    LocationEvaluator,
    Snapshot,
)
from .model import (
    LocationKind,
    MemberReport,
    ObservationStatus,
    ReconstructionReport,
    SourceInfo,
)
from .variables import (
    LocationSelector,
    VariableResolver,
)

__all__ = [
    'DictSnapshot',
    'LimitExceeded',
    'LocationEvaluator',
    'LocationKind',
    'LocationSelector',
    'MemberReport',
    'ObservationStatus',
    'ObservedByte',
    'PieceEvidence',
    'ReconstructionReport',
    'ResolvedPiece',
    'Snapshot',
    'SourceInfo',
    'VariableResolver',
    'coverage_from_bytes',
]
