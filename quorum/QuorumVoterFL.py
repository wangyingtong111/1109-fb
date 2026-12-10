"""
==========================================================================
 QuorumVoterFL.py
==========================================================================
Functional reference model for the weighted-quorum detector.

The model is intentionally written in plain Python so it can serve as an
independent oracle for the RTL implementation in randomized tests.
"""

from .QuorumVoterRTL import (
  STATE_AGREE,
  STATE_REJECT,
  STATE_UNKNOWN,
)


def quorum_decide( valids, votes, weights, threshold ):
  """Return (state, yes_w, no_w, miss_w) for one sample.

  valids and votes are sequences of 0/1 with one entry per channel;
  weights and threshold are non-negative integers.

  A channel contributes its weight to exactly one bucket:
    - yes_w  : valid channel whose vote is 1
    - no_w   : valid channel whose vote is 0
    - miss_w : invalid channel, regardless of the stale vote bit
  """

  yes_w = no_w = miss_w = 0
  for valid, vote, weight in zip( valids, votes, weights ):
    if not valid:
      miss_w += weight
    elif vote:
      yes_w += weight
    else:
      no_w += weight

  if yes_w >= threshold:
    state = STATE_AGREE
  elif yes_w + miss_w < threshold:
    state = STATE_REJECT
  else:
    state = STATE_UNKNOWN

  return int( state ), yes_w, no_w, miss_w


def validate_config( weights, threshold, max_weight ):
  """Return None when the config is legal, else a CFG_ERR_* code (int)."""

  from .QuorumVoterRTL import (
    CFG_ERR_NONE,
    CFG_ERR_THRESHOLD,
    CFG_ERR_WEIGHT_RANGE,
  )

  total = 0
  for weight in weights:
    if weight <= 0 or weight > max_weight:
      return int( CFG_ERR_WEIGHT_RANGE )
    total += weight

  if threshold <= 0 or threshold > total:
    return int( CFG_ERR_THRESHOLD )
  return int( CFG_ERR_NONE )
