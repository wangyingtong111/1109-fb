"""
==========================================================================
 QuorumVoterRTL.py
==========================================================================
Weighted-quorum detector for a fixed number of measurement channels.

Each channel contributes a configured weight once per sample. A channel
only contributes if its valid bit is asserted; stale vote bits on a
channel that has not produced a fresh reading are therefore ignored.

For every accepted sample the unit reports one of three conclusions:

  - STATE_AGREE   : the yes weight that was actually observed already
                    reaches the threshold, regardless of missing channels.
  - STATE_REJECT  : even if every missing channel had voted yes, the
                    threshold could not be reached (a definite no based
                    only on observed ballots).
  - STATE_UNKNOWN : neither bound settles the question; the missing
                    ballots could still flip either outcome.

An observed no and a channel that was not sampled are not the same
thing: the no ballot is counted against the quorum while the missing
channel only widens the unresolved interval.

The design uses a single shared combinational decision chain feeding a
one-deep output register plus a one-entry skid buffer. There is no
per-missing-pattern datapath and no inferred latch: every stored value
lives in an explicit flip-flop, so a steady stream of complete samples
still produces one report per cycle while the consumer may stall.
"""

from pymtl3 import *
from pymtl3.datatypes.bitstructs import bitstruct


#-------------------------------------------------------------------------
# Result / error encodings
#-------------------------------------------------------------------------

STATE_UNKNOWN = b2(0)
STATE_AGREE   = b2(1)
STATE_REJECT  = b2(2)

CFG_ERR_NONE         = b2(0)
CFG_ERR_WEIGHT_RANGE = b2(1)  # a weight is zero or wider than allowed
CFG_ERR_THRESHOLD    = b2(2)  # threshold is zero or above total weight


def make_report_msg( sum_nbits ):
  """Packed output message: conclusion plus the three weight totals."""

  stype = mk_bits( sum_nbits )

  @bitstruct
  class ReportMsg:
    state : Bits2
    yes_w : stype
    no_w  : stype
    miss_w: stype

  return ReportMsg


#-------------------------------------------------------------------------
# QuorumVoterRTL
#-------------------------------------------------------------------------

class QuorumVoterRTL( Component ):

  def construct( s, nchannels=3, weight_nbits=4 ):

    s.nchannels    = nchannels
    s.weight_nbits = weight_nbits
    # Worst-case total is nchannels * (2**weight_nbits - 1); size the
    # accumulators so the configured range never overflows.
    max_total      = nchannels * ( ( 1 << weight_nbits ) - 1 )
    s.sum_nbits    = max( 1, max_total.bit_length() )

    ReportMsg = make_report_msg( s.sum_nbits )

    wtype = mk_bits( weight_nbits )
    stype = mk_bits( s.sum_nbits )
    default_threshold = stype( ( nchannels // 2 ) + 1 )

    # ---------------- Interface ----------------

    # Input sample stream (val/rdy micro-protocol). The per-channel
    # valid/vote arrays carry the actual ballots; stale vote bits are
    # ignored wherever the matching valid bit is low.
    s.recv_val   = InPort( Bits1 )
    s.recv_rdy   = OutPort( Bits1 )
    s.valid_in   = [ InPort( Bits1 ) for _ in range( nchannels ) ]
    s.vote_in    = [ InPort( Bits1 ) for _ in range( nchannels ) ]

    # Configuration stream. A rejected update pulses cfg_err_val with a
    # CFG_ERR_* code and leaves the active configuration untouched. The
    # per-channel weights and the threshold are independent ports so the
    # design stays translation-friendly.
    s.cfg_val        = InPort( Bits1 )
    s.cfg_rdy        = OutPort( Bits1 )
    s.cfg_weight     = [ InPort( wtype ) for _ in range( nchannels ) ]
    s.cfg_threshold  = InPort( stype )
    s.cfg_err_val    = OutPort( Bits1 )
    s.cfg_err_code   = OutPort( Bits2 )

    # Report stream (val/rdy micro-protocol).
    s.send_val = OutPort( Bits1 )
    s.send_rdy = InPort ( Bits1 )
    s.send_msg = OutPort( ReportMsg )

    # ---------------- Configuration registers ----------------

    s.weight_reg    = [ Wire( wtype ) for _ in range( nchannels ) ]
    s.threshold_reg = Wire( stype )

    # ---------------- Output register + skid buffer ----------------

    s.out_val  = Wire( Bits1 )
    s.out_msg  = Wire( ReportMsg )
    s.skid_val = Wire( Bits1 )
    s.skid_msg = Wire( ReportMsg )

    # ---------------- Combinational decision ----------------

    s.yes_w    = Wire( stype )
    s.no_w     = Wire( stype )
    s.miss_w   = Wire( stype )
    s.decision = Wire( Bits2 )

    # One shared accumulation chain; the index is a static elaboration
    # constant, so the translated RTL contains nchannels adders rather
    # than a datapath per missing-pattern combination.
    s.acc_yes  = [ Wire( stype ) for _ in range( nchannels + 1 ) ]
    s.acc_no   = [ Wire( stype ) for _ in range( nchannels + 1 ) ]
    s.acc_miss = [ Wire( stype ) for _ in range( nchannels + 1 ) ]

    @update
    def up_decision():
      s.acc_yes[0]  @= 0
      s.acc_no[0]   @= 0
      s.acc_miss[0] @= 0

      for i in range( nchannels ):
        valid      = s.valid_in[i]
        vote       = s.vote_in[i]
        weight_ext = zext( s.weight_reg[i], s.sum_nbits )

        is_missing = valid == b1(0)
        is_yes     = ( valid == b1(1) ) & ( vote == b1(1) )
        is_no      = ( valid == b1(1) ) & ( vote == b1(0) )

        # A missing channel contributes zero to every observed total;
        # its full weight is only summed into the missing total.
        s.acc_yes[i+1]  @= s.acc_yes[i]  + ( weight_ext if is_yes else stype(0) )
        s.acc_no[i+1]   @= s.acc_no[i]   + ( weight_ext if is_no  else stype(0) )
        s.acc_miss[i+1] @= s.acc_miss[i] + ( weight_ext if is_missing else stype(0) )

      s.yes_w  @= s.acc_yes[nchannels]
      s.no_w   @= s.acc_no[nchannels]
      s.miss_w @= s.acc_miss[nchannels]

      # yes >= threshold: settled affirmative.
      # yes + miss < threshold: even all-missing-yes cannot reach it.
      # Otherwise the missing ballots keep the answer open.
      if s.yes_w >= s.threshold_reg:
        s.decision @= STATE_AGREE
      elif ( s.yes_w + s.miss_w ) < s.threshold_reg:
        s.decision @= STATE_REJECT
      else:
        s.decision @= STATE_UNKNOWN

    # ---------------- Handshake control ----------------

    # The output register drains whenever it is empty or being consumed
    # and the skid buffer is not about to back it up.
    s.out_drain  = Wire( Bits1 )
    s.skid_drain = Wire( Bits1 )
    s.accept     = Wire( Bits1 )

    @update
    def up_accept():
      out_empty   = s.out_val == b1(0)
      out_taken   = ( s.send_rdy == b1(1) ) & ( s.skid_val == b1(0) )
      s.out_drain  @= out_empty | out_taken
      s.skid_drain @= ( s.skid_val == b1(1) ) & ( s.out_drain == b1(1) )
      s.recv_rdy   @= s.out_drain
      s.accept     @= ( s.recv_val == b1(1) ) & ( s.out_drain == b1(1) )

    # ---------------- Output register / skid updates ----------------

    @update_ff
    def up_output_reg():
      if s.reset:
        s.out_val <<= 0
      elif s.out_drain:
        if s.skid_drain:
          # Forward the buffered report; its conclusion was frozen when
          # the report was accepted and cannot change with new config.
          s.out_val <<= 1
          s.out_msg <<= s.skid_msg
        elif s.accept:
          s.out_val <<= 1
          s.out_msg <<= ReportMsg( s.decision, s.yes_w, s.no_w, s.miss_w )
        else:
          s.out_val <<= 0

    @update_ff
    def up_skid_reg():
      if s.reset:
        s.skid_val <<= 0
      elif s.skid_drain:
        s.skid_val <<= 0
      elif s.accept & ( s.out_val == b1(1) ) & ( s.send_rdy == b1(0) ):
        # Output register is stalled this cycle; park the freshly
        # accepted, already-decided report in the skid buffer.
        s.skid_val <<= 1
        s.skid_msg <<= ReportMsg( s.decision, s.yes_w, s.no_w, s.miss_w )

    @update
    def up_send():
      s.send_val @= s.out_val
      s.send_msg @= s.out_msg

    # ---------------- Configuration validation and updates ----------------

    s.cfg_bad_weight    = Wire( Bits1 )
    s.cfg_bad_threshold = Wire( Bits1 )
    s.cfg_accept        = Wire( Bits1 )

    @update
    def up_cfg_check():
      total      = stype(0)
      bad_weight = b1(0)
      for i in range( nchannels ):
        w = s.cfg_weight[i]
        total      @= total + zext( w, s.sum_nbits )
        bad_weight @= bad_weight | ( w == wtype(0) )

      bad_threshold = ( s.cfg_threshold == stype(0) ) | ( s.cfg_threshold > total )
      s.cfg_bad_weight    @= bad_weight
      s.cfg_bad_threshold @= bad_threshold
      cfg_good = ( bad_weight == b1(0) ) & ( s.cfg_bad_threshold == b1(0) )
      s.cfg_accept        @= ( s.cfg_val == b1(1) ) & cfg_good
      s.cfg_rdy @= 1

    @update_ff
    def up_cfg_state():
      if s.reset:
        # Default: every channel has unit weight and a strict majority
        # of the configured channels is required.
        for i in range( nchannels ):
          s.weight_reg[i] <<= wtype(1)
        s.threshold_reg <<= default_threshold
      elif s.cfg_accept:
        for i in range( nchannels ):
          s.weight_reg[i] <<= s.cfg_weight[i]
        s.threshold_reg <<= s.cfg_threshold

    @update_ff
    def up_cfg_err():
      if s.reset:
        s.cfg_err_val  <<= 0
        s.cfg_err_code <<= CFG_ERR_NONE
      elif ( s.cfg_val == b1(1) ) & ( s.cfg_accept == b1(0) ):
        s.cfg_err_val <<= 1
        if s.cfg_bad_weight == b1(1):
          s.cfg_err_code <<= CFG_ERR_WEIGHT_RANGE
        else:
          s.cfg_err_code <<= CFG_ERR_THRESHOLD
      else:
        s.cfg_err_val  <<= 0
        s.cfg_err_code <<= CFG_ERR_NONE

  def line_trace( s ):
    return f"r[{s.recv_val}|{s.recv_rdy}] o[{s.send_val}|{s.send_rdy}]"
