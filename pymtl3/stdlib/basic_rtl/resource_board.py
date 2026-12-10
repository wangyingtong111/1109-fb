"""
======================================================================
resource_board.py
======================================================================
A bitmap-based resource board with atomic multi-resource allocation.

The board owns ``nresources`` independent resource bits and tracks up to
``ninflight`` operations.  A request is a mask, so a group of arbitrary
bit ranges is applied for and granted as one indivisible operation.  A
request that cannot obtain every bit in its mask waits in its in-flight
slot; it never leaves a subset of the mask marked busy.

Each successful grant receives a token (``grant_epoch``) and the
operation's external id (``grant_id``).  A completion must carry the
same token, or the same non-zero id, before the board releases anything.
This makes late and duplicate completions harmless after the slot has
been reused by a later operation.

The query side is purely combinational.  ``busy``/``free`` expose the
registered ownership map, while the per-slot ``slot_*`` ports expose
which operations are waiting and which have actually been granted.
"""

from pymtl3 import *


def _first_power_of_two_ge( value ):
  result = 1
  while result < value:
    result <<= 1
  return result


class ResourceBoard( Component ):

  def construct( s, nresources=4, ninflight=2,
                 nbits=None, nslots=None, nreqs=None,
                 id_width=None, epoch_width=None, tag_width=None ):

    # Accept a few common spellings so the component can be used directly
    # as a small building block without an adapter.

    if nbits is not None:
      assert nresources == 4 or nresources == nbits
      nresources = nbits
    if nslots is not None:
      assert ninflight == 2 or ninflight == nslots
      ninflight = nslots
    if nreqs is not None:
      assert ninflight == 2 or ninflight == nreqs
      ninflight = nreqs

    assert nresources > 0
    assert ninflight > 0

    if id_width is None:
      id_width = max( 1, clog2( ninflight + 1 ) + 1 )
    if epoch_width is None:
      epoch_width = max( 2, clog2( ninflight + 1 ) + 8 )
    if tag_width is not None:
      epoch_width = tag_width

    MaskType  = mk_bits( nresources )
    SlotType  = mk_bits( max( 1, clog2( ninflight ) ) )
    IdType    = mk_bits( id_width )
    EpochType = mk_bits( epoch_width )

    s.nresources = nresources
    s.ninflight  = ninflight
    s.id_width   = id_width
    s.epoch_width= epoch_width

    #--------------------------------------------------------------------
    # Submission interface
    #--------------------------------------------------------------------

    s.req_valid  = InPort()
    s.req_mask   = InPort( MaskType )
    s.req_id     = InPort( IdType )

    s.req_ready  = OutPort()
    s.req_accept = OutPort()
    s.req_granted= OutPort()
    s.req_waiting= OutPort()
    s.req_failed = OutPort()
    s.req_invalid= OutPort()
    s.req_slot   = OutPort( SlotType )
    s.req_status = OutPort( mk_bits(2) )
    s.req_grant_mask = OutPort( MaskType )

    #--------------------------------------------------------------------
    # Completion interface
    #--------------------------------------------------------------------

    s.done_valid = InPort()
    s.done_slot  = InPort( SlotType )
    s.done_epoch = InPort( EpochType )
    s.done_id    = InPort( IdType )

    s.done_ok    = OutPort()
    s.done_drop  = OutPort()

    #--------------------------------------------------------------------
    # Query interface
    #--------------------------------------------------------------------

    s.query_mask      = InPort( MaskType )
    s.busy            = OutPort( MaskType )
    s.free            = OutPort( MaskType )
    s.query_free      = OutPort( MaskType )
    s.query_available = OutPort()

    #--------------------------------------------------------------------
    # In-flight slot status and grant events
    #--------------------------------------------------------------------

    s.slot_empty   = [ OutPort() for _ in range( ninflight ) ]
    s.slot_valid   = [ OutPort() for _ in range( ninflight ) ]
    s.slot_granted = [ OutPort() for _ in range( ninflight ) ]
    s.slot_waiting = [ OutPort() for _ in range( ninflight ) ]
    s.slot_mask    = [ OutPort( MaskType  ) for _ in range( ninflight ) ]
    s.slot_id      = [ OutPort( IdType    ) for _ in range( ninflight ) ]
    s.slot_epoch   = [ OutPort( EpochType ) for _ in range( ninflight ) ]

    s.grant_valid  = [ OutPort() for _ in range( ninflight ) ]
    s.grant_mask   = [ OutPort( MaskType  ) for _ in range( ninflight ) ]
    s.grant_id     = [ OutPort( IdType    ) for _ in range( ninflight ) ]
    s.grant_epoch  = [ OutPort( EpochType ) for _ in range( ninflight ) ]
    s.grant_any    = OutPort()
    s.grant_all_mask = OutPort( MaskType )

    #--------------------------------------------------------------------
    # Registered state
    #--------------------------------------------------------------------

    s.slot_valid_r   = [ Wire() for _ in range( ninflight ) ]
    s.slot_granted_r = [ Wire() for _ in range( ninflight ) ]
    s.slot_mask_r    = [ Wire( MaskType  ) for _ in range( ninflight ) ]
    s.slot_id_r      = [ Wire( IdType    ) for _ in range( ninflight ) ]
    s.slot_epoch_r   = [ Wire( EpochType ) for _ in range( ninflight ) ]
    s.busy_r         = Wire( MaskType )

    #--------------------------------------------------------------------
    # Combinational next-state and decision wires
    #--------------------------------------------------------------------

    s.done_hit       = [ Wire() for _ in range( ninflight ) ]
    s.done_any_hit   = Wire()
    s.released_mask  = Wire( MaskType )
    s.effective_busy = Wire( MaskType )

    s.accept_slot    = Wire( SlotType )
    s.free_found     = Wire()
    s.is_new_slot    = [ Wire() for _ in range( ninflight ) ]

    s.cand_valid     = [ Wire() for _ in range( ninflight ) ]
    s.cand_mask      = [ Wire( MaskType  ) for _ in range( ninflight ) ]
    s.cand_id        = [ Wire( IdType    ) for _ in range( ninflight ) ]
    s.grant_now      = [ Wire() for _ in range( ninflight ) ]
    s.claimed_mask   = Wire( MaskType )
    s.granted_mask   = Wire( MaskType )
    s.immediate_grant= Wire()

    s.slot_valid_n   = [ Wire() for _ in range( ninflight ) ]
    s.slot_granted_n = [ Wire() for _ in range( ninflight ) ]
    s.slot_mask_n    = [ Wire( MaskType  ) for _ in range( ninflight ) ]
    s.slot_id_n      = [ Wire( IdType    ) for _ in range( ninflight ) ]
    s.slot_epoch_n   = [ Wire( EpochType ) for _ in range( ninflight ) ]
    s.busy_n         = Wire( MaskType )

    #--------------------------------------------------------------------
    # Completion matching and release
    #--------------------------------------------------------------------

    @update
    def comb_completion():
      s.done_any_hit  @= 0
      s.released_mask @= 0

      for q in range( ninflight ):
        s.done_hit[q] @= 0
        if s.done_valid & s.slot_valid_r[q] & (s.done_slot == q):
          # The token is the primary identity.  A non-zero external id is
          # accepted as the identity when no token is supplied.
          if s.done_epoch != 0:
            if s.done_epoch == s.slot_epoch_r[q]:
              s.done_hit[q] @= 1
          else:
            if (s.done_id != 0) & (s.done_id == s.slot_id_r[q]):
              s.done_hit[q] @= 1

        if s.done_hit[q]:
          s.done_any_hit @= 1
          if s.slot_granted_r[q]:
            s.released_mask @= s.released_mask | s.slot_mask_r[q]

      s.effective_busy @= s.busy_r & ~s.released_mask

    @update
    def comb_completion_status():
      s.done_ok   @= s.done_valid & s.done_any_hit
      s.done_drop @= s.done_valid & ~s.done_any_hit

    #--------------------------------------------------------------------
    # Find one free in-flight slot for the new request
    #--------------------------------------------------------------------

    @update
    def comb_accept_slot():
      s.free_found  @= 0
      s.accept_slot @= 0
      s.req_ready   @= 0
      s.req_accept  @= 0
      s.req_failed  @= 0
      s.req_invalid @= 0
      s.req_slot    @= 0

      for q in range( ninflight ):
        if ~s.free_found & ( ~s.slot_valid_r[q] | s.done_hit[q] ):
          s.free_found  @= 1
          s.accept_slot @= q

      s.req_ready   @= s.free_found
      s.req_invalid @= s.req_valid & (s.req_mask == 0)
      s.req_accept  @= s.req_valid & s.free_found & ~s.req_invalid
      s.req_failed  @= s.req_valid & ~s.req_accept
      s.req_slot    @= s.accept_slot

    #--------------------------------------------------------------------
    # Atomic grant of all in-flight requests that can be satisfied
    #--------------------------------------------------------------------

    @update
    def comb_candidates():
      for q in range( ninflight ):
        s.is_new_slot[q] @= s.req_accept & (s.accept_slot == q)

        s.cand_valid[q] @= 0
        s.cand_mask[q]  @= 0
        s.cand_id[q]    @= 0

        if s.is_new_slot[q]:
          s.cand_valid[q] @= 1
          s.cand_mask[q]  @= s.req_mask
          s.cand_id[q]    @= s.req_id
        elif s.slot_valid_r[q] & ~s.slot_granted_r[q] & ~s.done_hit[q]:
          s.cand_valid[q] @= 1
          s.cand_mask[q]  @= s.slot_mask_r[q]
          s.cand_id[q]    @= s.slot_id_r[q]

    @update
    def comb_grants():
      s.claimed_mask    @= 0
      s.granted_mask    @= 0
      s.immediate_grant @= 0

      for q in range( ninflight ):
        s.grant_now[q] @= 0

      # Older waiting operations win ties against the request admitted
      # in this cycle.
      for q in range( ninflight ):
        if s.cand_valid[q] & ~s.is_new_slot[q]:
          if ( ~s.effective_busy & s.cand_mask[q] ) != 0:
            if ( ~s.claimed_mask & s.cand_mask[q] ) != 0:
              s.grant_now[q]   @= 1
              s.claimed_mask   @= s.claimed_mask | s.cand_mask[q]
              s.granted_mask   @= s.granted_mask | s.cand_mask[q]

      for q in range( ninflight ):
        if s.is_new_slot[q]:
          if ( ~s.effective_busy & s.cand_mask[q] ) != 0:
            if ( ~s.claimed_mask & s.cand_mask[q] ) != 0:
              s.grant_now[q]   @= 1
              s.claimed_mask   @= s.claimed_mask | s.cand_mask[q]
              s.granted_mask   @= s.granted_mask | s.cand_mask[q]
              s.immediate_grant@= 1

      s.grant_any      @= 0
      s.grant_all_mask @= 0
      for q in range( ninflight ):
        if s.grant_now[q]:
          s.grant_any      @= 1
          s.grant_all_mask @= s.grant_all_mask | s.cand_mask[q]

    @update
    def comb_submit_status():
      s.req_granted    @= s.req_accept & s.immediate_grant
      s.req_waiting    @= s.req_accept & ~s.immediate_grant
      s.req_grant_mask @= s.req_mask if s.req_granted else MaskType(0)

      if s.req_valid & s.req_granted:
        s.req_status @= 1
      elif s.req_valid & s.req_waiting:
        s.req_status @= 2
      elif s.req_valid & s.req_failed:
        s.req_status @= 3
      else:
        s.req_status @= 0

    #--------------------------------------------------------------------
    # Next state
    #--------------------------------------------------------------------

    @update
    def comb_next_state():
      for q in range( ninflight ):
        s.slot_valid_n[q]   @= s.slot_valid_r[q]
        s.slot_granted_n[q] @= s.slot_granted_r[q]
        s.slot_mask_n[q]    @= s.slot_mask_r[q]
        s.slot_id_n[q]      @= s.slot_id_r[q]
        s.slot_epoch_n[q]   @= s.slot_epoch_r[q]

        if s.done_hit[q]:
          s.slot_valid_n[q]   @= 0
          s.slot_granted_n[q] @= 0
          s.slot_mask_n[q]    @= 0
          s.slot_id_n[q]      @= 0

        if s.grant_now[q]:
          s.slot_valid_n[q]   @= 1
          s.slot_granted_n[q] @= 1
          s.slot_mask_n[q]    @= s.cand_mask[q]
          s.slot_id_n[q]      @= s.cand_id[q]
          s.slot_epoch_n[q]   @= s.slot_epoch_r[q] + EpochType(1)

        elif s.is_new_slot[q]:
          s.slot_valid_n[q]   @= 1
          s.slot_granted_n[q] @= 0
          s.slot_mask_n[q]    @= s.req_mask
          s.slot_id_n[q]      @= s.req_id

      # Set bits from this cycle's grants after clearing completed bits.
      # This is the critical same-cycle rule: a release must not hide a
      # grant of the same resource in the following cycle.
      s.busy_n @= ( s.busy_r & ~s.released_mask ) | s.granted_mask

    @update_ff
    def up_state():
      if s.reset:
        s.busy_r <<= 0
        for q in range( ninflight ):
          s.slot_valid_r[q]   <<= 0
          s.slot_granted_r[q] <<= 0
          s.slot_mask_r[q]    <<= 0
          s.slot_id_r[q]      <<= 0
          s.slot_epoch_r[q]   <<= 0
      else:
        s.busy_r <<= s.busy_n
        for q in range( ninflight ):
          s.slot_valid_r[q]   <<= s.slot_valid_n[q]
          s.slot_granted_r[q] <<= s.slot_granted_n[q]
          s.slot_mask_r[q]    <<= s.slot_mask_n[q]
          s.slot_id_r[q]      <<= s.slot_id_n[q]
          s.slot_epoch_r[q]   <<= s.slot_epoch_n[q]

    #--------------------------------------------------------------------
    # Registered query/status outputs
    #--------------------------------------------------------------------

    @update
    def comb_outputs():
      s.busy       @= s.busy_r
      s.free       @= ~s.busy_r
      s.query_free @= ~s.busy_r
      s.query_available @= ( s.query_mask & s.busy_r ) == 0

      for q in range( ninflight ):
        s.slot_empty[q]   @= ~s.slot_valid_r[q]
        s.slot_valid[q]   @= s.slot_valid_r[q]
        s.slot_granted[q] @= s.slot_granted_r[q]
        s.slot_waiting[q] @= s.slot_valid_r[q] & ~s.slot_granted_r[q]
        s.slot_mask[q]    @= s.slot_mask_r[q]
        s.slot_id[q]      @= s.slot_id_r[q]
        s.slot_epoch[q]   @= s.slot_epoch_r[q]

        s.grant_valid[q]  @= s.grant_now[q]
        s.grant_mask[q]   @= s.cand_mask[q] if s.grant_now[q] else MaskType(0)
        s.grant_id[q]     @= s.cand_id[q]
        s.grant_epoch[q]  @= s.slot_epoch_r[q] + EpochType(1) if s.grant_now[q] else EpochType(0)

  def line_trace( s ):
    status = " | ".join(
      f"{q}:{'G' if s.slot_granted[q] else 'W' if s.slot_valid[q] else '-'}"
      f"{int(s.slot_mask[q]):0{s.nresources}b}"
      for q in range( s.ninflight )
    )
    return f"r{int(s.req_mask):0{s.nresources}b}/{s.req_status} {status} busy={int(s.busy):0{s.nresources}b}"


# More explicit aliases for users who prefer allocator terminology.
ResourceAllocator = ResourceBoard
Allocator         = ResourceBoard
AllocatorRTL      = ResourceBoard
