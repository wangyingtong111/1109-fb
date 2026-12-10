"""
==========================================================================
CalibrationStoreRTL.py
==========================================================================
Atomic calibration-pair store with a single-cycle publish event, a stable
held view of the last effective calibration, and a generation indexed
history lookup.

A candidate is made of a reference value and a compensation value.  Only an
explicit, valid commit can change the pair that is actually in use, so
changing the candidate inputs before a commit never affects the active
calibration.  Every accepted commit gets a fresh generation number even
when the two configurations have identical contents.

Read ports:

  * ``event_*``  : one-cycle pulse on the exact commit-accept cycle.  A
                   receiver that is not reading on that cycle reads zero and
                   cannot repeatedly drain the same confirmed calibration.
  * ``held_*``   : combinational view of the last effective calibration,
                   available on every cycle until a new calibration becomes
                   effective.
  * ``hist_*``   : one-cycle-latency, val/rdy history lookup.  A request in
                   flight captures its generation before any later commit and
                   is never preempted by a new configuration.

The history is stored in a ring-backed register file.  Increasing the number
of observable history entries only widens/deepens that storage; the data
carried by an in-flight lookup remains a fixed-size response token.
"""

from pymtl3 import *
from pymtl3.stdlib.basic_rtl import RegisterFileRst
from pymtl3.stdlib.queues import PipeQueueRTL


class CalibrationStoreRTL( Component ):

  def construct( s, data_nbits=16, hist_entries=4, inflight=2 ):

    assert data_nbits >= 1
    assert hist_entries >= 1
    assert inflight >= 1

    DataT  = mk_bits( data_nbits )
    GenT   = mk_bits( clog2( hist_entries + 1 ) )
    AddrT  = mk_bits( max( 1, clog2( hist_entries ) ) )

    # Ring entry layout, from MSB to LSB:
    #   valid | generation | overflow | result | reference | compensation

    entry_nbits = 1 + GenT.nbits + 1 + data_nbits + 2 * data_nbits
    EntryT = mk_bits( entry_nbits )

    comp_lsb = 0
    ref_lsb  = data_nbits
    res_lsb  = 2 * data_nbits
    ovf_lsb  = 3 * data_nbits
    gen_lsb  = 3 * data_nbits + 1
    val_lsb  = 3 * data_nbits + 1 + GenT.nbits

    # Fixed-size response token.  It does not depend on hist_entries.  The
    # first bit is the payload hit; queue rdy separately says a response is
    # present, so a miss still produces a zero-valued response.

    resp_nbits = 1 + GenT.nbits + 1 + data_nbits + 2 * data_nbits
    RespT = mk_bits( resp_nbits )

    r_comp_lsb = 0
    r_ref_lsb  = data_nbits
    r_res_lsb  = 2 * data_nbits
    r_ovf_lsb  = 3 * data_nbits
    r_gen_lsb  = 3 * data_nbits + 1
    r_val_lsb  = 3 * data_nbits + 1 + GenT.nbits

    #------------------------------------------------------------------
    # Candidate / commit interface
    #------------------------------------------------------------------

    s.cand_valid   = InPort ( Bits1 )
    s.cand_ref     = InPort ( DataT )
    s.cand_comp    = InPort ( DataT )
    s.commit_en    = InPort ( Bits1 )

    s.commit_rdy   = OutPort( Bits1 )
    s.commit_ack   = OutPort( Bits1 )
    s.commit_gen   = OutPort( GenT  )
    s.commit_ovf   = OutPort( Bits1)

    #------------------------------------------------------------------
    # Single-cycle publish-event port
    #------------------------------------------------------------------

    s.event_val    = OutPort( Bits1 )
    s.event_gen    = OutPort( GenT  )
    s.event_ref    = OutPort( DataT )
    s.event_comp   = OutPort( DataT )
    s.event_result = OutPort( DataT )
    s.event_ovf    = OutPort( Bits1)

    #------------------------------------------------------------------
    # Stable, continuously readable held calibration
    #------------------------------------------------------------------

    s.held_val     = OutPort( Bits1 )
    s.held_gen     = OutPort( GenT  )
    s.held_ref     = OutPort( DataT )
    s.held_comp    = OutPort( DataT )
    s.held_result  = OutPort( DataT )
    s.held_ovf     = OutPort( Bits1)

    #------------------------------------------------------------------
    # One-cycle-latency history lookup
    #------------------------------------------------------------------

    s.hist_en      = InPort ( Bits1 )
    s.hist_gen     = InPort ( GenT  )
    s.hist_rdy     = OutPort( Bits1 )

    s.hist_resp_rdy    = InPort ( Bits1 )
    s.hist_resp_val    = OutPort( Bits1 )
    s.hist_resp_hit    = OutPort( Bits1 )
    s.hist_resp_gen    = OutPort( GenT  )
    s.hist_resp_ref    = OutPort( DataT )
    s.hist_resp_comp   = OutPort( DataT )
    s.hist_resp_result = OutPort( DataT )
    s.hist_resp_ovf    = OutPort( Bits1 )

    #------------------------------------------------------------------
    # Active calibration state
    #------------------------------------------------------------------

    s.active_val  = Wire ( Bits1 )
    s.active_gen  = Wire ( GenT  )
    s.active_ref  = Wire ( DataT )
    s.active_comp = Wire ( DataT )
    s.active_res  = Wire ( DataT )
    s.active_ovf  = Wire ( Bits1 )

    s.commit_xfer = Wire ( Bits1 )
    s.next_gen    = Wire ( GenT  )
    s.result      = Wire ( DataT )
    s.overflow    = Wire ( Bits1 )
    s.write_addr  = Wire ( AddrT )
    s.write_entry = Wire ( EntryT )

    # Signed overflow: operands have one sign but the result has the other.

    s.overflow //= lambda: (
      ( s.cand_ref[ data_nbits - 1 ] == s.cand_comp[ data_nbits - 1 ] )
      & ( s.result[ data_nbits - 1 ] != s.cand_ref[ data_nbits - 1 ] )
    )

    s.result //= lambda: s.cand_ref + s.cand_comp
    s.commit_xfer //= lambda: s.commit_en & s.cand_valid
    s.commit_rdy  //= lambda: ~s.reset
    s.commit_ack  //= s.commit_xfer
    s.commit_ovf  //= s.overflow

    # The generation wraps through the same number space as a ring tag.
    # Zero is reserved for "no effective calibration" after reset.

    s.next_gen //= lambda: (
      GenT( 1 )
      if s.active_gen == GenT( hist_entries )
      else s.active_gen + GenT( 1 )
    )

    s.commit_gen //= lambda: s.next_gen if s.commit_xfer else s.active_gen

    if hist_entries == 1:
      s.write_addr //= AddrT( 0 )
    else:
      s.write_addr //= lambda: (
        AddrT( 0 ) if s.next_gen == GenT( hist_entries )
        else s.next_gen[ 0:AddrT.nbits ]
      )

    s.write_entry //= lambda: concat(
      Bits1( 1 ), s.next_gen, s.overflow, s.result, s.cand_ref, s.cand_comp
    )

    #------------------------------------------------------------------
    # History ring storage
    #------------------------------------------------------------------

    s.history = RegisterFileRst(
      EntryT, nregs=hist_entries, rd_ports=1, wr_ports=1, reset_value=EntryT(0)
    )

    s.history.raddr[0] //= (
      AddrT( 0 ) if hist_entries == 1
      else s.hist_gen[ 0:AddrT.nbits ]
    )
    s.history.wen[0]   //= s.commit_xfer
    s.history.waddr[0] //= s.write_addr
    s.history.wdata[0] //= s.write_entry

    s.hist_entry  = Wire( EntryT )
    s.entry_valid = Wire( Bits1 )
    s.entry_gen   = Wire( GenT  )

    s.hist_entry  //= s.history.rdata[0]
    s.entry_valid //= s.hist_entry[ val_lsb:val_lsb + 1 ]
    s.entry_gen   //= s.hist_entry[ gen_lsb:gen_lsb + GenT.nbits ]

    #------------------------------------------------------------------
    # In-flight responses are held in a fixed-depth pipe queue.  Each
    # response is self contained, so a later commit cannot alter it.
    #------------------------------------------------------------------

    s.resp_q = PipeQueueRTL( RespT, num_entries=inflight )

    s.hist_rdy //= s.resp_q.enq.rdy
    s.resp_q.enq.en  //= s.hist_en

    s.resp_q.enq.msg //= lambda: concat(
      s.entry_valid & ( s.entry_gen == s.hist_gen ),
      s.hist_gen,
      s.hist_entry[ ovf_lsb:ovf_lsb + 1 ],
      s.hist_entry[ res_lsb:res_lsb + data_nbits ],
      s.hist_entry[ ref_lsb:ref_lsb + data_nbits ],
      s.hist_entry[ comp_lsb:comp_lsb + data_nbits ],
    )

    s.resp_q.deq.en //= s.hist_resp_rdy
    s.resp_token = Wire( RespT )
    s.resp_token //= s.resp_q.deq.ret

    s.resp_hit = Wire( Bits1 )
    s.resp_hit //= s.resp_token[ r_val_lsb:r_val_lsb + 1 ]

    s.hist_resp_val    //= s.resp_q.deq.rdy
    s.hist_resp_hit    //= s.resp_hit
    s.hist_resp_gen    //= s.resp_token[ r_gen_lsb:r_gen_lsb + GenT.nbits ]

    # On a miss the requested generation is echoed, but all payload is zero.

    s.hist_resp_ref    //= lambda: (
      s.resp_token[ r_ref_lsb:r_ref_lsb + data_nbits ]
      if s.resp_hit else DataT( 0 )
    )
    s.hist_resp_comp   //= lambda: (
      s.resp_token[ r_comp_lsb:r_comp_lsb + data_nbits ]
      if s.resp_hit else DataT( 0 )
    )
    s.hist_resp_result //= lambda: (
      s.resp_token[ r_res_lsb:r_res_lsb + data_nbits ]
      if s.resp_hit else DataT( 0 )
    )
    s.hist_resp_ovf    //= lambda: (
      s.resp_token[ r_ovf_lsb:r_ovf_lsb + 1 ]
      if s.resp_hit else Bits1( 0 )
    )

    #------------------------------------------------------------------
    # Sequential active state.  All writes are fully guarded, keeping the
    # generated RTL latch free.
    #------------------------------------------------------------------

    @update_ff
    def up_active_state():
      if s.reset:
        s.active_val  <<= Bits1( 0 )
        s.active_gen  <<= GenT( 0 )
        s.active_ref  <<= DataT( 0 )
        s.active_comp <<= DataT( 0 )
        s.active_res  <<= DataT( 0 )
        s.active_ovf  <<= Bits1( 0 )
      elif s.commit_xfer:
        s.active_val  <<= Bits1( 1 )
        s.active_gen  <<= s.next_gen
        s.active_ref  <<= s.cand_ref
        s.active_comp <<= s.cand_comp
        s.active_res  <<= s.result
        s.active_ovf  <<= s.overflow

    #------------------------------------------------------------------
    # Held and event output ports
    #------------------------------------------------------------------

    s.held_val    //= s.active_val
    s.held_gen    //= s.active_gen
    s.held_ref    //= s.active_ref
    s.held_comp   //= s.active_comp
    s.held_result //= s.active_res
    s.held_ovf    //= s.active_ovf

    s.event_val //= s.commit_xfer
    s.event_gen //= lambda: s.next_gen if s.commit_xfer else GenT( 0 )
    s.event_ref //= lambda: s.cand_ref   if s.commit_xfer else DataT( 0 )
    s.event_comp //= lambda: s.cand_comp if s.commit_xfer else DataT( 0 )
    s.event_result //= lambda: s.result  if s.commit_xfer else DataT( 0 )
    s.event_ovf //= lambda: s.overflow   if s.commit_xfer else Bits1( 0 )

  def line_trace( s ):
    return (
      f"commit[en={s.commit_en} valid={s.cand_valid} ack={s.commit_ack} "
      f"gen={s.commit_gen} ovf={s.commit_ovf}] "
      f"held[v={s.held_val} gen={s.held_gen} ref={s.held_ref} "
      f"comp={s.held_comp}] "
      f"hist[en={s.hist_en} qgen={s.hist_gen} rdy={s.hist_rdy} "
      f"rv={s.hist_resp_val} rgen={s.hist_resp_gen}]"
    )
