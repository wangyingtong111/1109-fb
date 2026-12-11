"""
======================================================================
crossbars.py
======================================================================
Combinational crossbar.

The crossbar combinationally routes any of the ``n_inlets`` input ports
to any of the ``n_outlets`` output ports based on the per-outlet select
signal.

- ``n_inlets`` and ``n_outlets`` can be different (non-square). The
  legacy square instantiation ``Crossbar( nports, dtype )`` is still
  supported.
- The select signal of every outlet is ``max(1, clog2(n_inlets))`` bits
  wide, so it can encode values that do not correspond to any input
  when ``n_inlets`` is not a power of two. Selecting such an
  unassigned input number makes the corresponding output drive the
  zero value of ``dtype`` (in both Python simulation and the generated
  Verilog) instead of crashing the simulation.
- Outlets can be disabled with ``disabled_outlets`` (or, equivalently,
  by not listing them in ``enabled_outlets``). Disabled outlets keep
  their original port index in ``out``/``sel``, ignore their select
  signal, and constantly drive the zero value of ``dtype``. The enable
  information is baked into a constant bit mask, so synthesis prunes
  all data-selection logic of disabled outlets.

The interface is purely combinational and does not add any clock
latency. Every outlet is routed by its own independent logic, so
toggling one outlet never pollutes the state of any other outlet, and
multiple enabled outlets can select the same input (including a valid
zero input) in the same cycle.
"""

from pymtl3 import *

class Crossbar( Component ):

  def construct( s, n_inlets=None, n_outlets=None, dtype=None, nports=None,
                 enabled_outlets=None, disabled_outlets=None ):

    #-------------------------------------------------------------------
    # Resolve constructor arguments
    #-------------------------------------------------------------------

    # Backward compatibility with the legacy square form
    # Crossbar( nports, dtype ): if the second positional argument is
    # not an integer it must be the data type of a square crossbar.
    if nports is None and n_outlets is not None and \
       not isinstance( n_outlets, int ):
      nports    = n_inlets
      dtype     = n_outlets
      n_inlets  = None
      n_outlets = None

    if nports is not None:
      assert isinstance( nports, int ) and nports > 0
      if n_inlets  is None: n_inlets  = nports
      if n_outlets is None: n_outlets = nports

    assert isinstance( n_inlets, int ) and n_inlets > 0, \
      f'n_inlets must be a positive integer, got {n_inlets}'
    if n_outlets is None:
      n_outlets = n_inlets
    assert isinstance( n_outlets, int ) and n_outlets > 0, \
      f'n_outlets must be a positive integer, got {n_outlets}'
    if dtype is None:
      dtype = Bits1

    #-------------------------------------------------------------------
    # Resolve enabled/disabled outlets
    #-------------------------------------------------------------------

    # Each spec can be a collection of outlet indices or a list of
    # booleans of length n_outlets.
    def _to_index_set( spec ):
      if spec is None:
        return None
      if isinstance( spec, (list, tuple) ) and len( spec ) == n_outlets \
         and all( isinstance( x, bool ) for x in spec ):
        return { i for i, x in enumerate( spec ) if x }
      return set( spec )

    en_set  = _to_index_set( enabled_outlets  )
    dis_set = _to_index_set( disabled_outlets )

    for name, idx_set in ( ('enabled_outlets',  en_set ),
                           ('disabled_outlets', dis_set) ):
      if idx_set is not None:
        assert all( isinstance( i, int ) and 0 <= i < n_outlets
                    for i in idx_set ), \
          f'{name} contains an out-of-range outlet index for ' \
          f'{n_outlets} outlets: {sorted( idx_set )}'

    enabled = []
    for i in range( n_outlets ):
      en = True if en_set is None else ( i in en_set )
      if dis_set is not None and i in dis_set:
        en = False
      enabled.append( en )

    #-------------------------------------------------------------------
    # Interface
    #-------------------------------------------------------------------

    sel_nbits = max( 1, clog2( n_inlets ) )

    s.in_ = [ InPort  ( dtype )     for _ in range( n_inlets  ) ]
    s.out = [ OutPort ( dtype )     for _ in range( n_outlets ) ]
    s.sel = [ InPort  ( sel_nbits ) for _ in range( n_outlets ) ]

    #-------------------------------------------------------------------
    # Combinational logic
    #-------------------------------------------------------------------

    # Constant bit mask of the enabled outlets. Since it is a compile
    # time constant, synthesis prunes the data-selection logic of every
    # disabled outlet and ties the outlet to the zero constant.
    en_mask_value = 0
    for i, en in enumerate( enabled ):
      if en:
        en_mask_value |= 1 << i
    en_mask = mk_bits( n_outlets )( en_mask_value )

    zero = dtype()

    @update
    def comb_logic():
      for i in range( n_outlets ):
        s.out[i] @= zero
        if en_mask[i]:
          # n_inlets-1 always fits in the select bit width, while
          # n_inlets itself might not (e.g. 4 inputs, 2-bit select).
          if s.sel[i] <= n_inlets - 1:
            s.out[i] @= s.in_[ s.sel[i] ]

  def line_trace( s ):
    in_str  = ' '.join( [ str(x) for x in s.in_ ] )
    sel_str = ' '.join( [ str(x) for x in s.sel ] )
    out_str = ' '.join( [ str(x) for x in s.out ] )
    return f"{in_str} ( {sel_str} ) {out_str}"
