import py_misc_utils.alog as alog
import py_misc_utils.num_utils as pynu

import pyxhdl as X


class DSamplerIfc(X.Interface):

  PORT = 'CLK, RST_N, DIN, CHADDR, RDEN, =RISE_DATA, =FALL_DATA, =RISE_SEQ, =FALL_SEQ, ' \
    '=RISE_VALID, =FALL_VALID, =PAIR_VALID, =STATUS, =EMPTY, =FULL, =OVFL'

  # Observation window status values (STATUS output).
  STATUS_NONE = 0
  STATUS_RISE_ONLY = 1
  STATUS_FALL_ONLY = 2
  STATUS_PAIR = 3

  def __init__(self, clk, rst_n, *,
               num_channels=1,
               width=1,
               max_inflight=2,
               seq_bits=8):
    addr_size = pynu.address_bits(max_inflight)
    fsize = 2**addr_size
    if fsize != max_inflight:
      alog.info(f'DSampler max_inflight {max_inflight} rounded to {fsize}')

    super().__init__('DSAMPLER',
                     num_channels=num_channels,
                     width=width,
                     max_inflight=fsize,
                     addr_size=addr_size,
                     seq_bits=seq_bits)
    self.mkfield('CLK', clk)
    self.mkfield('RST_N', rst_n)
    self.mkfield('DIN', X.mkarray(X.Bits(width), num_channels))
    self.mkfield('CHADDR', X.Uint(num_channels.bit_length()))
    self.mkfield('RDEN', X.BIT)
    self.mkfield('RISE_DATA', X.Bits(width))
    self.mkfield('FALL_DATA', X.Bits(width))
    self.mkfield('RISE_SEQ', X.Uint(seq_bits))
    self.mkfield('FALL_SEQ', X.Uint(seq_bits))
    self.mkfield('RISE_VALID', X.BIT)
    self.mkfield('FALL_VALID', X.BIT)
    self.mkfield('PAIR_VALID', X.BIT)
    self.mkfield('STATUS', X.Uint(2))
    self.mkfield('EMPTY', X.BIT)
    self.mkfield('FULL', X.BIT)
    self.mkfield('OVFL', X.BIT)


class DSampler(X.Entity):
  # Samples the input channels on both edges of the clock (dual-edge
  # sampling). Each confirmed edge is recorded as an event carrying the data
  # sample and the sequence tag of the observation window it belongs to, so
  # that a rising-edge event and a falling-edge event of the same window can
  # be recognized as a complete pair, while unpaired events (a falling edge
  # seen before any rising edge of the current round, or a rising edge whose
  # window has not completed yet) and unconsumed leftovers from previous
  # windows remain individually distinguishable by their time attribution.
  #
  # The reader selects a channel with CHADDR and observes its oldest
  # unconsumed events; RDEN consumes the currently observed window (a
  # complete pair, or an unpaired fall-only event). Events are recorded only
  # on real clock edges, so stable levels are never counted more than once
  # into the same window, and unread results keep their sequence tags for as
  # long as they stay in flight (up to max_inflight windows per channel).

  PORTS = f'*IFC:{__name__}.DSamplerIfc.PORT'

  @X.hdl_process(kind=X.ROOT_PROCESS)
  def root(self):
    esize = IFC.num_channels * IFC.max_inflight

    rise_data = X.mkreg(X.mkarray(X.Bits(IFC.width), esize))
    rise_seq = X.mkreg(X.mkarray(X.Uint(IFC.seq_bits), esize))
    fall_data = X.mkreg(X.mkarray(X.Bits(IFC.width), esize))
    fall_seq = X.mkreg(X.mkarray(X.Uint(IFC.seq_bits), esize))

    ptr_size = IFC.addr_size + 1
    rise_wptr = X.mkreg(X.mkarray(X.Uint(ptr_size), IFC.num_channels))
    rise_rptr = X.mkreg(X.mkarray(X.Uint(ptr_size), IFC.num_channels))
    fall_wptr = X.mkreg(X.mkarray(X.Uint(ptr_size), IFC.num_channels))
    fall_rptr = X.mkreg(X.mkarray(X.Uint(ptr_size), IFC.num_channels))

    # Sequence tag of the observation window currently being assembled.
    win_seq = X.mkreg(X.mkarray(X.Uint(IFC.seq_bits), IFC.num_channels))

    rise_ovfl = X.mkreg(X.mkarray(X.BIT, IFC.num_channels))
    fall_ovfl = X.mkreg(X.mkarray(X.BIT, IFC.num_channels))

  @X.hdl_process(proc_mode='comb')
  def observe(self):
    fsize = IFC.max_inflight

    rise_valid = X.mkwire(X.BIT)
    fall_valid = X.mkwire(X.BIT)
    rseq = X.mkwire(X.Uint(IFC.seq_bits))
    fseq = X.mkwire(X.Uint(IFC.seq_bits))

    IFC.RISE_DATA = 0
    IFC.FALL_DATA = 0
    IFC.RISE_SEQ = 0
    IFC.FALL_SEQ = 0
    IFC.RISE_VALID = 0
    IFC.FALL_VALID = 0
    IFC.PAIR_VALID = 0
    IFC.STATUS = DSamplerIfc.STATUS_NONE
    IFC.EMPTY = 1
    IFC.FULL = 0
    IFC.OVFL = 0

    for i in range(IFC.num_channels):
      if IFC.CHADDR == i:
        rise_valid = rise_rptr[i] != rise_wptr[i]
        fall_valid = fall_rptr[i] != fall_wptr[i]
        rseq = rise_seq[i * fsize + (rise_rptr[i] % fsize)]
        fseq = fall_seq[i * fsize + (fall_rptr[i] % fsize)]

        IFC.RISE_DATA = rise_data[i * fsize + (rise_rptr[i] % fsize)]
        IFC.FALL_DATA = fall_data[i * fsize + (fall_rptr[i] % fsize)]
        IFC.RISE_SEQ = rseq
        IFC.FALL_SEQ = fseq
        IFC.RISE_VALID = rise_valid
        IFC.FALL_VALID = fall_valid

        if rise_valid and fall_valid and rseq == fseq:
          IFC.PAIR_VALID = 1
          IFC.STATUS = DSamplerIfc.STATUS_PAIR
        elif fall_valid:
          IFC.PAIR_VALID = 0
          IFC.STATUS = DSamplerIfc.STATUS_FALL_ONLY
        elif rise_valid:
          IFC.PAIR_VALID = 0
          IFC.STATUS = DSamplerIfc.STATUS_RISE_ONLY
        else:
          IFC.PAIR_VALID = 0
          IFC.STATUS = DSamplerIfc.STATUS_NONE

        IFC.EMPTY = (not rise_valid) and (not fall_valid)
        IFC.FULL = ((rise_wptr[i] % fsize == rise_rptr[i] % fsize) and (rise_wptr[i] != rise_rptr[i])) or \
          ((fall_wptr[i] % fsize == fall_rptr[i] % fsize) and (fall_wptr[i] != fall_rptr[i]))
        IFC.OVFL = rise_ovfl[i] or fall_ovfl[i]

  @X.hdl_process(sens='+IFC.CLK')
  def rise(self):
    fsize = IFC.max_inflight
    msize = 2**IFC.seq_bits
    hsize = 2**(IFC.seq_bits - 1)

    nseq = X.mkwire(X.Uint(IFC.seq_bits))
    rise_full = X.mkwire(X.BIT)
    rise_valid = X.mkwire(X.BIT)
    fall_valid = X.mkwire(X.BIT)
    rseq = X.mkwire(X.Uint(IFC.seq_bits))
    fseq = X.mkwire(X.Uint(IFC.seq_bits))
    sdiff = X.mkwire(X.Uint(IFC.seq_bits))

    for i in range(IFC.num_channels):
      if IFC.RST_N != 1:
        rise_wptr[i] = 0
        rise_rptr[i] = 0
        fall_rptr[i] = 0
        win_seq[i] = 0
        rise_ovfl[i] = 0
      else:
        # A new observation window opens at every rising edge, and the edge
        # sample is recorded with the window sequence tag.
        nseq = win_seq[i] + 1
        rise_full = (rise_wptr[i] % fsize == rise_rptr[i] % fsize) and (rise_wptr[i] != rise_rptr[i])

        if rise_full:
          rise_ovfl[i] = 1
        else:
          rise_data[i * fsize + (rise_wptr[i] % fsize)] = IFC.DIN[i]
          rise_seq[i * fsize + (rise_wptr[i] % fsize)] = nseq
          rise_wptr[i] = rise_wptr[i] + 1

        win_seq[i] = nseq

        # Confirmed observations are consumed only when the reader takes
        # them; unread results keep their sequence tags. The unpaired fall
        # detection uses a wrap-safe sequence distance, so that sequence
        # tags keep their meaning across counter wraparound.
        if IFC.RDEN and IFC.CHADDR == i:
          rise_valid = rise_rptr[i] != rise_wptr[i]
          fall_valid = fall_rptr[i] != fall_wptr[i]
          rseq = rise_seq[i * fsize + (rise_rptr[i] % fsize)]
          fseq = fall_seq[i * fsize + (fall_rptr[i] % fsize)]
          sdiff = (rseq - fseq) % msize

          if rise_valid and fall_valid and rseq == fseq:
            rise_rptr[i] = rise_rptr[i] + 1
            fall_rptr[i] = fall_rptr[i] + 1
          elif fall_valid and ((not rise_valid) or (sdiff != 0 and sdiff < hsize)):
            fall_rptr[i] = fall_rptr[i] + 1

  @X.hdl_process(sens='-IFC.CLK')
  def fall(self):
    fsize = IFC.max_inflight

    fall_full = X.mkwire(X.BIT)

    for i in range(IFC.num_channels):
      if IFC.RST_N != 1:
        fall_wptr[i] = 0
        fall_ovfl[i] = 0
      else:
        # The falling-edge sample belongs to the observation window that is
        # currently open; a falling edge seen before any rising edge (warm
        # start) gets the initial window tag, and is therefore recognizable
        # as an unpaired (fall-only) event.
        fall_full = (fall_wptr[i] % fsize == fall_rptr[i] % fsize) and (fall_wptr[i] != fall_rptr[i])

        if fall_full:
          fall_ovfl[i] = 1
        else:
          fall_data[i * fsize + (fall_wptr[i] % fsize)] = IFC.DIN[i]
          fall_seq[i * fsize + (fall_wptr[i] % fsize)] = win_seq[i]
          fall_wptr[i] = fall_wptr[i] + 1


def _new_model(num_channels, seq_bits):
  return dict(
    din=[0] * num_channels,
    rden=0,
    chaddr=0,
    msize=2**seq_bits,
    hsize=2**(seq_bits - 1),
    seq=[0] * num_channels,
    rise=[dict() for _ in range(num_channels)],
    fall=[dict() for _ in range(num_channels)],
    rh=[0] * num_channels,
    rt=[0] * num_channels,
    fh=[0] * num_channels,
    ft=[0] * num_channels,
    rovfl=[0] * num_channels,
    fovfl=[0] * num_channels,
  )


def _model_reset(model):
  for ch in range(len(model['seq'])):
    model['seq'][ch] = 0
    model['rise'][ch] = dict()
    model['fall'][ch] = dict()
    model['rh'][ch] = 0
    model['rt'][ch] = 0
    model['fh'][ch] = 0
    model['ft'][ch] = 0
    model['rovfl'][ch] = 0
    model['fovfl'][ch] = 0


def _model_pop(model, ch):
  # Mirrors the DUT consume logic, evaluated with the pre-edge queue state.
  rise_valid = model['rh'][ch] < model['rt'][ch]
  fall_valid = model['fh'][ch] < model['ft'][ch]
  if rise_valid and fall_valid and \
      model['rise'][ch][model['rh'][ch]][0] == model['fall'][ch][model['fh'][ch]][0]:
    model['rh'][ch] += 1
    model['fh'][ch] += 1
  elif fall_valid:
    if not rise_valid:
      model['fh'][ch] += 1
    else:
      rseq = model['rise'][ch][model['rh'][ch]][0]
      fseq = model['fall'][ch][model['fh'][ch]][0]
      sdiff = (rseq - fseq) % model['msize']
      if sdiff != 0 and sdiff < model['hsize']:
        model['fh'][ch] += 1


def _model_posedge(model, fsize):
  for ch in range(len(model['seq'])):
    rise_full = (model['rt'][ch] - model['rh'][ch]) >= fsize

    if model['rden'] and model['chaddr'] == ch:
      _model_pop(model, ch)

    model['seq'][ch] = (model['seq'][ch] + 1) % model['msize']
    if rise_full:
      model['rovfl'][ch] = 1
    else:
      model['rise'][ch][model['rt'][ch]] = (model['seq'][ch], model['din'][ch])
      model['rt'][ch] += 1


def _model_negedge(model, fsize):
  for ch in range(len(model['seq'])):
    fall_full = (model['ft'][ch] - model['fh'][ch]) >= fsize

    if fall_full:
      model['fovfl'][ch] = 1
    else:
      model['fall'][ch][model['ft'][ch]] = (model['seq'][ch], model['din'][ch])
      model['ft'][ch] += 1


def _model_expect(model, ch, fsize):
  rise_valid = model['rh'][ch] < model['rt'][ch]
  fall_valid = model['fh'][ch] < model['ft'][ch]
  rseq, rdata = model['rise'][ch][model['rh'][ch]] if rise_valid else (0, 0)
  fseq, fdata = model['fall'][ch][model['fh'][ch]] if fall_valid else (0, 0)
  pair = rise_valid and fall_valid and rseq == fseq

  if pair:
    status = DSamplerIfc.STATUS_PAIR
  elif fall_valid:
    status = DSamplerIfc.STATUS_FALL_ONLY
  elif rise_valid:
    status = DSamplerIfc.STATUS_RISE_ONLY
  else:
    status = DSamplerIfc.STATUS_NONE

  return dict(rise_valid=int(rise_valid),
              fall_valid=int(fall_valid),
              pair_valid=int(pair),
              status=status,
              rise_seq=rseq,
              rise_data=rdata,
              fall_seq=fseq,
              fall_data=fdata,
              empty=int(not rise_valid and not fall_valid),
              full=int((model['rt'][ch] - model['rh'][ch]) >= fsize or
                       (model['ft'][ch] - model['fh'][ch]) >= fsize),
              ovfl=int(model['rovfl'][ch] != 0 or model['fovfl'][ch] != 0))


class Test(X.Entity):

  ARGS = dict(clock_frequency=100e6,
              num_channels=2,
              width=8,
              max_inflight=4,
              seq_bits=8)

  @X.hdl_process(kind=X.ROOT_PROCESS)
  def root(self):
    from . import clock

    CLK = X.mkreg(X.BIT)

    clock.Clock(CLK=CLK,
                frequency=clock_frequency)

    RST_N = X.mkreg(X.BIT)

    self.ifc = DSamplerIfc(CLK, RST_N,
                           num_channels=num_channels,
                           width=width,
                           max_inflight=max_inflight,
                           seq_bits=seq_bits)

    DSampler(IFC=self.ifc)

  @X.hdl_process(kind=X.INIT_PROCESS)
  def test_run(self):
    import random

    from pyxhdl import xlib as XL
    from pyxhdl import testbench as TB

    fsize = 2**pynu.address_bits(max_inflight)

    # The generated code has a 100ps time resolution; all the waits must be
    # multiples of it, and must not land on a clock edge.
    tprec = 1e-10
    qp = max(tprec, round(1.0 / clock_frequency / 4 / tprec) * tprec)

    model = _new_model(num_channels, seq_bits)

    RST_N = 0
    self.ifc.RDEN = 0
    self.ifc.CHADDR = 0
    for i in range(num_channels):
      self.ifc.DIN[i] = 0

    # ------------------------------------------------------------------
    # Phase A: warm start with a falling edge first. The fall event has no
    # matching rising edge of the current round, and must be recognizable
    # as a fall-only observation.
    # ------------------------------------------------------------------
    XL.wait_rising(CLK)
    XL.wait_falling(CLK)
    XL.wait_rising(CLK)
    XL.wait_falling(CLK)

    _model_reset(model)

    self.ifc.DIN[0] = 0xA5
    model['din'][0] = 0xA5

    XL.wait_rising(CLK)
    XL.wait_for(qp)
    RST_N = 1

    XL.wait_falling(CLK)
    _model_negedge(model, fsize)
    XL.wait_for(qp)

    exp = _model_expect(model, 0, fsize)
    TB.compare_value(self.ifc.STATUS, DSamplerIfc.STATUS_FALL_ONLY, msg=' : A1 STATUS')
    TB.compare_value(self.ifc.FALL_VALID, exp['fall_valid'], msg=' : A1 FALL_VALID')
    TB.compare_value(self.ifc.RISE_VALID, exp['rise_valid'], msg=' : A1 RISE_VALID')
    TB.compare_value(self.ifc.PAIR_VALID, exp['pair_valid'], msg=' : A1 PAIR_VALID')
    TB.compare_value(self.ifc.FALL_SEQ, exp['fall_seq'], msg=' : A1 FALL_SEQ')
    TB.compare_value(self.ifc.FALL_DATA, exp['fall_data'], msg=' : A1 FALL_DATA')
    TB.compare_value(self.ifc.EMPTY, exp['empty'], msg=' : A1 EMPTY')

    # A rising edge opens window 1; both observation ends are now high, but
    # the different sequence tags show this is not a complete pair.
    self.ifc.DIN[0] = 0x11
    model['din'][0] = 0x11

    XL.wait_rising(CLK)
    _model_posedge(model, fsize)
    XL.wait_for(qp)

    exp = _model_expect(model, 0, fsize)
    TB.compare_value(self.ifc.RISE_VALID, exp['rise_valid'], msg=' : A2 RISE_VALID')
    TB.compare_value(self.ifc.FALL_VALID, exp['fall_valid'], msg=' : A2 FALL_VALID')
    TB.compare_value(self.ifc.PAIR_VALID, exp['pair_valid'], msg=' : A2 PAIR_VALID')
    TB.compare_value(self.ifc.STATUS, exp['status'], msg=' : A2 STATUS')
    TB.compare_value(self.ifc.RISE_SEQ, exp['rise_seq'], msg=' : A2 RISE_SEQ')
    TB.compare_value(self.ifc.FALL_SEQ, exp['fall_seq'], msg=' : A2 FALL_SEQ')
    TB.compare_value(self.ifc.RISE_DATA, exp['rise_data'], msg=' : A2 RISE_DATA')

    # The falling edge of window 1 completes the pair behind the orphan fall.
    self.ifc.DIN[0] = 0x22
    model['din'][0] = 0x22

    XL.wait_falling(CLK)
    _model_negedge(model, fsize)
    XL.wait_for(qp)

    # Consume the orphan fall alone; the head must advance to the pair.
    self.ifc.DIN[0] = 0x33
    model['din'][0] = 0x33
    self.ifc.RDEN = 1
    model['rden'] = 1

    XL.wait_rising(CLK)
    _model_posedge(model, fsize)
    XL.wait_for(qp)
    self.ifc.RDEN = 0
    model['rden'] = 0

    # The complete pair must be queryable at most one cycle after the
    # falling edge that completed it.
    exp = _model_expect(model, 0, fsize)
    TB.compare_value(self.ifc.PAIR_VALID, exp['pair_valid'], msg=' : A3 PAIR_VALID')
    TB.compare_value(self.ifc.STATUS, exp['status'], msg=' : A3 STATUS')
    TB.compare_value(self.ifc.RISE_SEQ, exp['rise_seq'], msg=' : A3 RISE_SEQ')
    TB.compare_value(self.ifc.FALL_SEQ, exp['fall_seq'], msg=' : A3 FALL_SEQ')
    TB.compare_value(self.ifc.RISE_DATA, exp['rise_data'], msg=' : A3 RISE_DATA')
    TB.compare_value(self.ifc.FALL_DATA, exp['fall_data'], msg=' : A3 FALL_DATA')

    # Leave the pair unconsumed across more window activity: the observation
    # ends stay high, but the sequence tags still identify them as the old
    # window (leftover), not as a newly completed pair.
    self.ifc.DIN[0] = 0x44
    model['din'][0] = 0x44

    XL.wait_falling(CLK)
    _model_negedge(model, fsize)
    XL.wait_for(qp)

    self.ifc.DIN[0] = 0x55
    model['din'][0] = 0x55

    XL.wait_rising(CLK)
    _model_posedge(model, fsize)
    XL.wait_for(qp)

    exp = _model_expect(model, 0, fsize)
    TB.compare_value(self.ifc.PAIR_VALID, exp['pair_valid'], msg=' : A4 PAIR_VALID')
    TB.compare_value(self.ifc.RISE_SEQ, exp['rise_seq'], msg=' : A4 RISE_SEQ')
    TB.compare_value(self.ifc.FALL_SEQ, exp['fall_seq'], msg=' : A4 FALL_SEQ')
    TB.compare_value(self.ifc.RISE_DATA, exp['rise_data'], msg=' : A4 RISE_DATA')
    TB.compare_value(self.ifc.FALL_DATA, exp['fall_data'], msg=' : A4 FALL_DATA')

    # Consume the leftover pair; the head must advance to the next window
    # exactly once (no double counting of the same window).
    self.ifc.RDEN = 1
    model['rden'] = 1

    XL.wait_rising(CLK)
    _model_posedge(model, fsize)
    XL.wait_for(qp)
    self.ifc.RDEN = 0
    model['rden'] = 0

    exp = _model_expect(model, 0, fsize)
    TB.compare_value(self.ifc.PAIR_VALID, exp['pair_valid'], msg=' : A5 PAIR_VALID')
    TB.compare_value(self.ifc.RISE_SEQ, exp['rise_seq'], msg=' : A5 RISE_SEQ')
    TB.compare_value(self.ifc.FALL_SEQ, exp['fall_seq'], msg=' : A5 FALL_SEQ')
    TB.compare_value(self.ifc.RISE_DATA, exp['rise_data'], msg=' : A5 RISE_DATA')
    TB.compare_value(self.ifc.FALL_DATA, exp['fall_data'], msg=' : A5 FALL_DATA')

    # ------------------------------------------------------------------
    # Phase B: warm start with a rising edge first, then a continuous
    # stream of windows consumed at the dual-edge sampling rhythm.
    # ------------------------------------------------------------------
    RST_N = 0
    self.ifc.DIN[0] = 0
    model['din'][0] = 0

    XL.wait_falling(CLK)
    XL.wait_rising(CLK)
    XL.wait_falling(CLK)

    _model_reset(model)

    XL.wait_for(qp)
    RST_N = 1

    # Rise-only must be recognizable right after the first rising edge.
    self.ifc.DIN[0] = 0x71
    model['din'][0] = 0x71

    XL.wait_rising(CLK)
    _model_posedge(model, fsize)
    XL.wait_for(qp)

    exp = _model_expect(model, 0, fsize)
    TB.compare_value(self.ifc.STATUS, exp['status'], msg=' : B1 STATUS')
    TB.compare_value(self.ifc.RISE_VALID, exp['rise_valid'], msg=' : B1 RISE_VALID')
    TB.compare_value(self.ifc.FALL_VALID, exp['fall_valid'], msg=' : B1 FALL_VALID')
    TB.compare_value(self.ifc.PAIR_VALID, exp['pair_valid'], msg=' : B1 PAIR_VALID')
    TB.compare_value(self.ifc.RISE_SEQ, exp['rise_seq'], msg=' : B1 RISE_SEQ')
    TB.compare_value(self.ifc.RISE_DATA, exp['rise_data'], msg=' : B1 RISE_DATA')

    # Stream windows, consuming each complete pair before the next one.
    for w in range(6):
      rdata = random.randint(0, 2**width - 1)
      fdata = random.randint(0, 2**width - 1)

      self.ifc.DIN[0] = fdata
      model['din'][0] = fdata

      XL.wait_falling(CLK)
      _model_negedge(model, fsize)
      XL.wait_for(qp)

      # The complete pair is queryable at most one cycle after completion.
      exp = _model_expect(model, 0, fsize)
      TB.compare_value(self.ifc.PAIR_VALID, exp['pair_valid'], msg=f' : B2 PAIR_VALID w={w}')
      TB.compare_value(self.ifc.STATUS, exp['status'], msg=f' : B2 STATUS w={w}')
      TB.compare_value(self.ifc.RISE_SEQ, exp['rise_seq'], msg=f' : B2 RISE_SEQ w={w}')
      TB.compare_value(self.ifc.FALL_SEQ, exp['fall_seq'], msg=f' : B2 FALL_SEQ w={w}')
      TB.compare_value(self.ifc.RISE_DATA, exp['rise_data'], msg=f' : B2 RISE_DATA w={w}')
      TB.compare_value(self.ifc.FALL_DATA, exp['fall_data'], msg=f' : B2 FALL_DATA w={w}')

      self.ifc.RDEN = 1
      model['rden'] = 1
      self.ifc.DIN[0] = rdata
      model['din'][0] = rdata

      XL.wait_rising(CLK)
      _model_posedge(model, fsize)
      XL.wait_for(qp)
      self.ifc.RDEN = 0
      model['rden'] = 0

      # The head advanced to the next window exactly once (no double count).
      exp = _model_expect(model, 0, fsize)
      TB.compare_value(self.ifc.RISE_SEQ, exp['rise_seq'], msg=f' : B3 RISE_SEQ w={w}')
      TB.compare_value(self.ifc.RISE_DATA, exp['rise_data'], msg=f' : B3 RISE_DATA w={w}')

    # ------------------------------------------------------------------
    # Phase C: the reader stops accepting for a while (events keep their
    # time attribution while in flight), then resumes and drains the
    # pending windows in order.
    # ------------------------------------------------------------------
    stall = fsize - 1
    for w in range(stall):
      data = random.randint(0, 2**width - 1)

      self.ifc.DIN[0] = data
      model['din'][0] = data

      XL.wait_falling(CLK)
      _model_negedge(model, fsize)
      XL.wait_for(qp)

      XL.wait_rising(CLK)
      _model_posedge(model, fsize)
      XL.wait_for(qp)

    # The oldest unconsumed pair is still there, with its own sequence tag.
    exp = _model_expect(model, 0, fsize)
    TB.compare_value(self.ifc.PAIR_VALID, exp['pair_valid'], msg=' : C1 PAIR_VALID')
    TB.compare_value(self.ifc.RISE_SEQ, exp['rise_seq'], msg=' : C1 RISE_SEQ')
    TB.compare_value(self.ifc.FALL_SEQ, exp['fall_seq'], msg=' : C1 FALL_SEQ')
    TB.compare_value(self.ifc.OVFL, exp['ovfl'], msg=' : C1 OVFL')

    # Resume reading: all the in-flight windows come out in order.
    for w in range(stall):
      XL.wait_falling(CLK)
      _model_negedge(model, fsize)
      XL.wait_for(qp)

      exp = _model_expect(model, 0, fsize)
      TB.compare_value(self.ifc.PAIR_VALID, exp['pair_valid'], msg=f' : C2 PAIR_VALID w={w}')
      TB.compare_value(self.ifc.RISE_SEQ, exp['rise_seq'], msg=f' : C2 RISE_SEQ w={w}')
      TB.compare_value(self.ifc.FALL_SEQ, exp['fall_seq'], msg=f' : C2 FALL_SEQ w={w}')
      TB.compare_value(self.ifc.RISE_DATA, exp['rise_data'], msg=f' : C2 RISE_DATA w={w}')
      TB.compare_value(self.ifc.FALL_DATA, exp['fall_data'], msg=f' : C2 FALL_DATA w={w}')

      self.ifc.RDEN = 1
      model['rden'] = 1

      XL.wait_rising(CLK)
      _model_posedge(model, fsize)
      XL.wait_for(qp)
      self.ifc.RDEN = 0
      model['rden'] = 0

    # ------------------------------------------------------------------
    # Phase D: overflow. More windows than the in-flight limit are produced
    # without any read; the OVFL flag reports the overrun.
    # ------------------------------------------------------------------
    for w in range(fsize + 2):
      data = random.randint(0, 2**width - 1)

      self.ifc.DIN[0] = data
      model['din'][0] = data

      XL.wait_falling(CLK)
      _model_negedge(model, fsize)
      XL.wait_for(qp)

      XL.wait_rising(CLK)
      _model_posedge(model, fsize)
      XL.wait_for(qp)

    exp = _model_expect(model, 0, fsize)
    TB.compare_value(self.ifc.FULL, exp['full'], msg=' : D1 FULL')
    TB.compare_value(self.ifc.OVFL, exp['ovfl'], msg=' : D1 OVFL')

    # The oldest windows are still available, in order, after the overrun.
    self.ifc.RDEN = 1
    model['rden'] = 1
    for w in range(fsize):
      XL.wait_falling(CLK)
      _model_negedge(model, fsize)
      XL.wait_for(qp)

      exp = _model_expect(model, 0, fsize)
      TB.compare_value(self.ifc.RISE_SEQ, exp['rise_seq'], msg=f' : D2 RISE_SEQ w={w}')
      TB.compare_value(self.ifc.RISE_DATA, exp['rise_data'], msg=f' : D2 RISE_DATA w={w}')
      TB.compare_value(self.ifc.FALL_SEQ, exp['fall_seq'], msg=f' : D2 FALL_SEQ w={w}')
      TB.compare_value(self.ifc.FALL_DATA, exp['fall_data'], msg=f' : D2 FALL_DATA w={w}')

      XL.wait_rising(CLK)
      _model_posedge(model, fsize)
      XL.wait_for(qp)

    self.ifc.RDEN = 0
    model['rden'] = 0

    if num_channels > 1:
      # ------------------------------------------------------------------
      # Phase E: channels are independent. Each channel keeps its own windows
      # and sequence tags.
      # ------------------------------------------------------------------
      RST_N = 0
      self.ifc.DIN[0] = 0
      self.ifc.DIN[1] = 0
      model['din'][0] = 0
      model['din'][1] = 0

      XL.wait_falling(CLK)
      XL.wait_rising(CLK)
      XL.wait_falling(CLK)

      _model_reset(model)

      XL.wait_for(qp)
      RST_N = 1

      for w in range(3):
        data0 = random.randint(0, 2**width - 1)
        data1 = random.randint(0, 2**width - 1)

        self.ifc.DIN[0] = data0
        self.ifc.DIN[1] = data1
        model['din'][0] = data0
        model['din'][1] = data1

        XL.wait_rising(CLK)
        _model_posedge(model, fsize)
        XL.wait_for(qp)

        data0 = random.randint(0, 2**width - 1)
        data1 = random.randint(0, 2**width - 1)

        self.ifc.DIN[0] = data0
        self.ifc.DIN[1] = data1
        model['din'][0] = data0
        model['din'][1] = data1

        XL.wait_falling(CLK)
        _model_negedge(model, fsize)
        XL.wait_for(qp)

      # Drain channel 0, then channel 1, and verify their independent windows.
      self.ifc.CHADDR = 0
      model['chaddr'] = 0
      self.ifc.RDEN = 1
      model['rden'] = 1

      for w in range(3):
        exp = _model_expect(model, 0, fsize)
        TB.compare_value(self.ifc.RISE_SEQ, exp['rise_seq'], msg=f' : E1 RISE_SEQ w={w}')
        TB.compare_value(self.ifc.RISE_DATA, exp['rise_data'], msg=f' : E1 RISE_DATA w={w}')
        TB.compare_value(self.ifc.FALL_SEQ, exp['fall_seq'], msg=f' : E1 FALL_SEQ w={w}')
        TB.compare_value(self.ifc.FALL_DATA, exp['fall_data'], msg=f' : E1 FALL_DATA w={w}')

        XL.wait_rising(CLK)
        _model_posedge(model, fsize)
        XL.wait_for(qp)

        XL.wait_falling(CLK)
        _model_negedge(model, fsize)
        XL.wait_for(qp)

      self.ifc.CHADDR = 1
      model['chaddr'] = 1

      # Let the combinational outputs settle on the new channel; the wait
      # must not land on a clock edge.
      XL.wait_for(tprec)

      for w in range(3):
        exp = _model_expect(model, 1, fsize)
        TB.compare_value(self.ifc.RISE_SEQ, exp['rise_seq'], msg=f' : E2 RISE_SEQ w={w}')
        TB.compare_value(self.ifc.RISE_DATA, exp['rise_data'], msg=f' : E2 RISE_DATA w={w}')
        TB.compare_value(self.ifc.FALL_SEQ, exp['fall_seq'], msg=f' : E2 FALL_SEQ w={w}')
        TB.compare_value(self.ifc.FALL_DATA, exp['fall_data'], msg=f' : E2 FALL_DATA w={w}')

        XL.wait_rising(CLK)
        _model_posedge(model, fsize)
        XL.wait_for(qp)

        XL.wait_falling(CLK)
        _model_negedge(model, fsize)
        XL.wait_for(qp)

      self.ifc.RDEN = 0
      model['rden'] = 0

    XL.finish()


UNIT_TESTS = (Test,)
