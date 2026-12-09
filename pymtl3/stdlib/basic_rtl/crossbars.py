"""
======================================================================
Crossbar.py
======================================================================
"""

from pymtl3 import *


class Crossbar( Component ):

  def construct( s, nports, dtype ):

    s.in_ = [ InPort  ( dtype )     for _ in range( nports ) ]
    s.out = [ OutPort ( dtype )     for _ in range( nports ) ]
    s.sel = [ InPort  ( clog2( nports ) ) for _ in range( nports ) ]

    @update
    def comb_logic():
      for i in range( nports ):
        s.out[i] @= s.in_[ s.sel[ i ] ]

  def line_trace( s ):
    in_str  = ' '.join( [ str(x) for x in s.in_ ] )
    sel_str = ' '.join( [ str(x) for x in s.sel ] )
    out_str = ' '.join( [ str(x) for x in s.out ] )
    return f"{in_str} ( {sel_str} ) {out_str}"


class VersionedCrossbar( Component ):
  """A multicast crossbar with atomic, versioned route changes.

  Each output presents a sample from its configured input and holds it until
  ``out_rdy`` accepts it.  Outputs that share a group change routes together.
  A commit that moves an output between groups is one transaction spanning all
  old and new groups, so no visible route can be half old and half new.
  Groups are atomic commit cohorts; multicast is formed by assigning the same
  source to multiple outputs.

  ``cfg_src`` and ``cfg_group`` describe the latest desired route table.
  Raising ``commit`` while ``commit_ready`` is high accepts that table and
  echoes its version on ``accept_version``.  The per-group ``accepted`` pulse
  marks admission, ``pending`` marks an admitted but not yet active table,
  and ``effective`` marks the cycle in which the last old word retires.
  ``active_version`` changes immediately after that edge.  An output's
  ``out_version`` identifies the version of the word it currently presents.

  The accepted desired table remains visible on the config ports.  An
  unrelated commit must leave an already pending group's desired entries
  unchanged; otherwise it is treated as a conflicting rewrite of that group.

  The data path has one held word per output and one pending transaction per
  group.  New commits are rejected while any affected group already has a
  pending transaction, which bounds pending state under arbitrary backpressure.
  """

  def construct( s, ninputs, noutputs, dtype, ngroups=1,
                 init_src=None, init_group=None,
                 version_width=8, init_version=0 ):

    assert ninputs > 0
    assert noutputs > 0
    assert ngroups > 0
    assert version_width > 0

    src_type   = mk_bits( max( 1, clog2( ninputs  ) ) )
    group_type = mk_bits( max( 1, clog2( ngroups  ) ) )
    ver_type   = mk_bits( version_width )
    mask_type  = mk_bits( ngroups )
    src_has_unused_code   = ninputs < ( 1 << src_type.nbits )
    group_has_unused_code = ngroups < ( 1 << group_type.nbits )

    if init_src is None:
      init_src = [ 0 ] * noutputs
    if init_group is None:
      init_group = [ 0 ] * noutputs

    assert len( init_src ) == noutputs
    assert len( init_group ) == noutputs
    for src in init_src:
      assert 0 <= src < ninputs
    for group in init_group:
      assert 0 <= group < ngroups

    s.init_src     = [ Wire( src_type ) for _ in range( noutputs ) ]
    s.init_group   = [ Wire( group_type ) for _ in range( noutputs ) ]
    s.init_version = Wire( ver_type )
    for o in range( noutputs ):
      s.init_src[o]   //= src_type( init_src[o] )
      s.init_group[o] //= group_type( init_group[o] )
    s.init_version //= ver_type( init_version )

    s.in_     = [ InPort( dtype ) for _ in range( ninputs ) ]
    s.in_val  = [ InPort() for _ in range( ninputs ) ]
    s.in_rdy  = [ OutPort() for _ in range( ninputs ) ]

    s.out         = [ OutPort( dtype ) for _ in range( noutputs ) ]
    s.out_val     = [ OutPort() for _ in range( noutputs ) ]
    s.out_rdy     = [ InPort() for _ in range( noutputs ) ]
    s.out_version = [ OutPort( ver_type ) for _ in range( noutputs ) ]
    s.out_group   = [ OutPort( group_type ) for _ in range( noutputs ) ]

    s.cfg_src   = [ InPort( src_type ) for _ in range( noutputs ) ]
    s.cfg_group = [ InPort( group_type ) for _ in range( noutputs ) ]
    s.commit    = InPort()
    s.commit_version = InPort( ver_type )

    s.commit_ready  = OutPort()
    s.commit_accept = OutPort()
    s.accept_version = OutPort( ver_type )

    s.accepted      = [ OutPort() for _ in range( ngroups ) ]
    s.effective     = [ OutPort() for _ in range( ngroups ) ]
    s.pending       = [ OutPort() for _ in range( ngroups ) ]
    s.active_version = [ OutPort( ver_type ) for _ in range( ngroups ) ]

    s.active_src   = [ OutPort( src_type ) for _ in range( noutputs ) ]
    s.active_group = [ OutPort( group_type ) for _ in range( noutputs ) ]

    s.state_src          = [ Wire( src_type ) for _ in range( noutputs ) ]
    s.state_group        = [ Wire( group_type ) for _ in range( noutputs ) ]
    s.group_version      = [ Wire( ver_type ) for _ in range( ngroups ) ]

    s.hold_valid         = [ Wire() for _ in range( noutputs ) ]
    s.hold_word          = [ Wire( dtype ) for _ in range( noutputs ) ]
    s.hold_version       = [ Wire( ver_type ) for _ in range( noutputs ) ]

    s.pending_valid      = [ Wire() for _ in range( ngroups ) ]
    s.pending_version    = [ Wire( ver_type ) for _ in range( ngroups ) ]
    s.pending_mask       = [ Wire( mask_type ) for _ in range( ngroups ) ]

    s.pending_out        = [ Wire() for _ in range( noutputs ) ]
    s.pending_out_src    = [ Wire( src_type ) for _ in range( noutputs ) ]
    s.pending_out_group  = [ Wire( group_type ) for _ in range( noutputs ) ]
    s.pending_out_mask   = [ Wire( mask_type ) for _ in range( noutputs ) ]

    s.sample_word        = [ Wire( dtype ) for _ in range( noutputs ) ]
    s.sample_valid       = [ Wire() for _ in range( noutputs ) ]
    s.sample_version     = [ Wire( ver_type ) for _ in range( noutputs ) ]

    s.cfg_changed        = [ Wire() for _ in range( noutputs ) ]
    s.cfg_base_group     = [ Wire( group_type ) for _ in range( noutputs ) ]
    s.cfg_affected       = [ Wire() for _ in range( ngroups ) ]
    s.affected_mask      = Wire( mask_type )
    s.cfg_valid          = Wire()

    s.drain_ready        = [ Wire() for _ in range( ngroups ) ]
    s.apply_pending      = [ Wire() for _ in range( ngroups ) ]
    s.out_apply          = [ Wire() for _ in range( noutputs ) ]

    s.apply_init         = Wire()
    s.overlap_pending    = Wire()
    s.commit_ready_w     = Wire()
    s.commit_accept_w    = Wire()

    for i in range( ninputs ):
      s.in_rdy[i] //= 1

    for o in range( noutputs ):
      connect( s.out[o],          s.sample_word[o] )
      connect( s.out_val[o],      s.sample_valid[o] )
      connect( s.out_version[o],  s.sample_version[o] )
      connect( s.out_group[o],    s.state_group[o] )
      connect( s.active_src[o],   s.state_src[o] )
      connect( s.active_group[o], s.state_group[o] )

    for g in range( ngroups ):
      connect( s.pending[g],        s.pending_valid[g] )
      connect( s.active_version[g], s.group_version[g] )

    @update
    def comb_outputs():
      for o in range( noutputs ):

        frozen = Bits1(0)
        for g in range( ngroups ):
          if s.state_group[o] == g:
            frozen = frozen | s.pending_valid[g]

        version = ver_type( 0 )
        for g in range( ngroups ):
          if s.state_group[o] == g:
            version = s.group_version[g]

        if s.hold_valid[o]:
          s.sample_word[o]    @= s.hold_word[o]
          s.sample_valid[o]   @= 1
          s.sample_version[o] @= s.hold_version[o]
        elif frozen:
          s.sample_word[o]    @= 0
          s.sample_valid[o]   @= 0
          s.sample_version[o] @= version
        else:
          s.sample_word[o]    @= s.in_[ s.state_src[o] ]
          s.sample_valid[o]   @= s.in_val[ s.state_src[o] ]
          s.sample_version[o] @= version

    if src_has_unused_code and group_has_unused_code:
      @update
      def comb_valid():
        valid = Bits1(1)
        for o in range( noutputs ):
          valid = valid & ( s.cfg_src[o] < ninputs )
          valid = valid & ( s.cfg_group[o] < ngroups )
        s.cfg_valid @= valid

    elif src_has_unused_code:
      @update
      def comb_valid():
        valid = Bits1(1)
        for o in range( noutputs ):
          valid = valid & ( s.cfg_src[o] < ninputs )
        s.cfg_valid @= valid

    elif group_has_unused_code:
      @update
      def comb_valid():
        valid = Bits1(1)
        for o in range( noutputs ):
          valid = valid & ( s.cfg_group[o] < ngroups )
        s.cfg_valid @= valid

    else:
      @update
      def comb_valid():
        s.cfg_valid @= 1

    @update
    def comb_config():

      for o in range( noutputs ):
        base_src   = src_type( 0 )
        base_group = group_type( 0 )
        if s.pending_out[o]:
          base_src   = s.pending_out_src[o]
          base_group = s.pending_out_group[o]
        else:
          base_src   = s.state_src[o]
          base_group = s.state_group[o]

        s.cfg_changed[o] @= ( s.cfg_src[o] != base_src ) | \
                            ( s.cfg_group[o] != base_group )
        s.cfg_base_group[o] @= base_group

      for g in range( ngroups ):
        hit = Bits1(0)
        for o in range( noutputs ):
          hit = hit | ( s.cfg_changed[o] & ( s.cfg_base_group[o] == g ) )
          hit = hit | ( s.cfg_changed[o] & ( s.cfg_group[o] == g ) )
        s.cfg_affected[g] @= hit

      mask = mask_type( 0 )
      for g in range( ngroups ):
        if s.cfg_affected[g]:
          mask[g] = 1
      s.affected_mask @= mask

      for g in range( ngroups ):
        ready = Bits1(1)
        for o in range( noutputs ):
          if s.state_group[o] == g:
            can_release = ( ~s.hold_valid[o] &
                            ( ~s.sample_valid[o] | s.out_rdy[o] ) ) | \
                          ( s.hold_valid[o] & s.out_rdy[o] )
            ready = ready & can_release
        s.drain_ready[g] @= ready

      for g in range( ngroups ):
        ready = s.pending_valid[g]
        for h in range( ngroups ):
          if s.pending_mask[g][h]:
            ready = ready & s.drain_ready[h]
        s.apply_pending[g] @= ready

      for o in range( noutputs ):
        hit = Bits1(0)
        for g in range( ngroups ):
          if s.pending_out_mask[o][g]:
            hit = hit | s.apply_pending[g]
        s.out_apply[o] @= s.pending_out[o] & hit

      overlap = Bits1(0)
      for g in range( ngroups ):
        overlap = overlap | ( s.cfg_affected[g] & s.apply_pending[g] )
      s.overlap_pending @= overlap

      ready = s.cfg_valid
      for g in range( ngroups ):
        if s.cfg_affected[g]:
          ready = ready & ( ~s.pending_valid[g] | s.apply_pending[g] )
      s.commit_ready_w @= ready
      s.commit_accept_w @= s.commit & ready

      all_drain = Bits1(1)
      for g in range( ngroups ):
        if s.cfg_affected[g]:
          all_drain = all_drain & s.drain_ready[g]
      s.apply_init @= s.commit & ready & ~overlap & all_drain

    @update
    def comb_ack():
      s.commit_ready  @= s.commit_ready_w
      s.commit_accept @= s.commit_accept_w

      if s.commit_accept_w:
        s.accept_version @= s.commit_version
      else:
        s.accept_version @= 0

      for g in range( ngroups ):
        s.accepted[g]  @= s.commit_accept_w & s.cfg_affected[g]
        s.effective[g] @= s.apply_pending[g] | ( s.apply_init & s.cfg_affected[g] )

    @update_ff
    def ff_state():
      if s.reset:
        for o in range( noutputs ):
          s.state_src[o]           <<= s.init_src[o]
          s.state_group[o]         <<= s.init_group[o]
          s.hold_valid[o]          <<= 0
          s.hold_word[o]           <<= 0
          s.hold_version[o]        <<= s.init_version
          s.pending_out[o]         <<= 0
          s.pending_out_src[o]     <<= s.init_src[o]
          s.pending_out_group[o]   <<= s.init_group[o]
          s.pending_out_mask[o]    <<= 0

        for g in range( ngroups ):
          s.group_version[g]   <<= s.init_version
          s.pending_valid[g]   <<= 0
          s.pending_version[g] <<= s.init_version
          s.pending_mask[g]    <<= 0

      else:
        for o in range( noutputs ):
          if s.hold_valid[o]:
            if s.out_rdy[o]:
              s.hold_valid[o] <<= 0
          else:
            if s.sample_valid[o] & ~s.out_rdy[o]:
              s.hold_valid[o]   <<= 1
              s.hold_word[o]    <<= s.sample_word[o]
              s.hold_version[o] <<= s.sample_version[o]

        for g in range( ngroups ):
          if s.apply_pending[g]:
            s.group_version[g]   <<= s.pending_version[g]
            s.pending_valid[g]   <<= 0

        for o in range( noutputs ):
          if s.out_apply[o]:
            s.state_src[o]       <<= s.pending_out_src[o]
            s.state_group[o]     <<= s.pending_out_group[o]
            s.pending_out[o]     <<= 0

        if s.commit_accept_w:
          for g in range( ngroups ):
            if s.cfg_affected[g]:
              if s.apply_init:
                s.group_version[g] <<= s.commit_version
                s.pending_valid[g] <<= 0
              else:
                s.pending_valid[g]   <<= 1
                s.pending_version[g] <<= s.commit_version
                s.pending_mask[g]    <<= s.affected_mask

          for o in range( noutputs ):
            if s.cfg_changed[o]:
              if s.apply_init:
                s.state_src[o]        <<= s.cfg_src[o]
                s.state_group[o]      <<= s.cfg_group[o]
                s.pending_out[o]      <<= 0
              else:
                s.pending_out[o]        <<= 1
                s.pending_out_src[o]    <<= s.cfg_src[o]
                s.pending_out_group[o]  <<= s.cfg_group[o]
                s.pending_out_mask[o]   <<= s.affected_mask

  @property
  def cfg_sel( s ):
    return getattr( s, 'cfg_src', None )

  @property
  def sel( s ):
    return getattr( s, 'cfg_src', None )

  @property
  def commit_valid( s ):
    return getattr( s, 'commit', None )

  @property
  def cfg_version( s ):
    return getattr( s, 'commit_version', None )

  def line_trace( s ):
    ins = ' '.join( str(x) for x in s.in_ )
    outs = ' '.join( f"{o}:{v}@{ver}" for o,v,ver in
                     zip( s.out, s.out_val, s.out_version ) )
    return f"{ins} | {outs} | ready={s.commit_ready} accept={s.commit_accept}"


ReconfigurableCrossbar = VersionedCrossbar
GroupedCrossbar       = VersionedCrossbar
MulticastCrossbar     = VersionedCrossbar
