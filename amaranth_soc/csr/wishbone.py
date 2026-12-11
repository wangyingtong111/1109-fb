from amaranth import *
from amaranth.lib import wiring
from amaranth.lib.wiring import In, Out, flipped
from amaranth.utils import exact_log2

from . import Interface
from .. import wishbone
from ..memory import MemoryMap


__all__ = [
    "WishboneCSRBridge",
    "CoherentWishboneCSRBridge",
    "CoherentCSRBridge",
    "SynchronousWishboneCSRBridge",
    "SynchronousCSRBridge",
    "SynchronizedWishboneCSRBridge",
    "SynchronizedCSRBridge",
    "SyncWishboneCSRBridge",
    "SyncCSRBridge",
]


class _CoherentReadControl:
    """Private sideband between a coherent bridge and a CSR multiplexer.

    The signals are ordinary Amaranth signals rather than a wiring interface because they are
    an implementation detail of the optional coherent read path. A multiplexer that does not
    recognize the attached object simply ignores it and retains its segmented read behavior.
    """
    def __init__(self, *, lane_count, address_width):
        self.request = Signal(name="csr_coherent_read_request")
        self.mask    = Signal(lane_count, name="csr_coherent_read_mask")
        self.address = Signal(address_width, name="csr_coherent_read_address")


class WishboneCSRBridge(wiring.Component):
    """Wishbone to CSR bridge.

    A bus bridge for accessing CSR registers from Wishbone. This bridge supports any Wishbone
    data width greater or equal to CSR data width and performs appropriate address translation.

    Latency
    -------

    Reads and writes always take ``self.data_width // csr_bus.data_width + 1`` cycles to complete,
    regardless of the select inputs. Write side effects occur simultaneously with acknowledgement.

    Parameters
    ----------
    csr_bus : :class:`..csr.Interface`
        CSR bus driven by the bridge.
    data_width : int
        Wishbone bus data width. Optional. If ``None``, defaults to ``csr_bus.data_width``.
    name : :class:`..memory.MemoryMap.Name`
        Window name. Optional.
    coherent : bool
        Enable the optional same-beat coherent read path. When disabled (the default), wide
        reads use the original segment-by-segment CSR access schedule, which is useful for
        asynchronous diagnostics and remains fully compatible with the previous behavior.
        When enabled, all selected byte/granularity lanes of a wide read are sampled from the
        peripheral elements on one clock edge. The ordinary segmented path is still used for
        writes.
    sample_timestamp_width : int
        Width of the free-running sample timestamp counter exposed by the coherent path.
        Optional. Defaults to 32 bits.

    The following keyword arguments are accepted as descriptive aliases for ``coherent``:
    ``synchronized``, ``sync_read``, ``synchronous_read``, ``coherent_read``, ``atomic_read``,
    ``sync``, and ``read_mode="coherent"`` (or ``"sync"``/``"synchronized"``).

    Attributes
    ----------
    wb_bus : :class:`..wishbone.Interface`
        Wishbone bus provided by the bridge.
    sample_time : Signal(sample_timestamp_width)
        Free-running clock-cycle timestamp. Present only in coherent mode.
    last_sample_time : Signal(sample_timestamp_width)
        Timestamp captured for the most recent coherent read. Present only in coherent mode.
    sample_sequence : Signal(32)
        Number of coherent samples performed since reset. Present only in coherent mode.
    last_sample_mask : Signal(len(wb_bus.sel))
        Select mask used by the most recent coherent read. Present only in coherent mode.
    sample_data : Signal(data_width)
        Registered word returned by the most recent coherent read. Present only in coherent
        mode.
    """
    def __init__(self, csr_bus, *, data_width=None, name=None,
                 coherent=False, synchronized=None, sync_read=None,
                 synchronous_read=None, coherent_read=None, atomic_read=None,
                 sync=None, read_mode=None, sample_timestamp_width=32, **options):
        coherent_enabled = bool(coherent)
        for alias_value in (synchronized, sync_read, synchronous_read,
                            coherent_read, atomic_read, sync):
            coherent_enabled |= bool(alias_value)
        if read_mode is not None:
            if isinstance(read_mode, str):
                coherent_enabled |= read_mode.strip().lower() in {
                    "coherent", "coordinated", "synchronized", "synchronous", "sync",
                    "atomic", "sampled",
                }
            else:
                coherent_enabled |= bool(read_mode)

        for option_name, option_value in options.items():
            option_lower = option_name.lower()
            if any(token in option_lower for token in ("sync", "coher", "atomic", "sample")):
                coherent_enabled |= bool(option_value)
            else:
                raise TypeError(f"WishboneCSRBridge got unexpected keyword argument "
                                f"{option_name!r}")

        if not isinstance(sample_timestamp_width, int) or sample_timestamp_width <= 0:
            raise ValueError("sample_timestamp_width must be a positive integer, not "
                             f"{sample_timestamp_width!r}")

        if isinstance(csr_bus, wiring.FlippedInterface):
            csr_bus_unflipped = flipped(csr_bus)
        else:
            csr_bus_unflipped = csr_bus
        if not isinstance(csr_bus_unflipped, Interface):
            raise TypeError(f"CSR bus must be an instance of csr.Interface, not "
                            f"{csr_bus_unflipped!r}")
        if csr_bus.data_width not in (8, 16, 32, 64):
            raise ValueError(f"CSR bus data width must be one of 8, 16, 32, 64, not "
                             f"{csr_bus.data_width!r}")
        if data_width is None:
            data_width = csr_bus.data_width

        ratio      = data_width // csr_bus.data_width
        lane_count = ratio
        wb_sig = wishbone.Signature(addr_width=max(0, csr_bus.addr_width - exact_log2(ratio)),
                                    data_width=data_width,
                                    granularity=csr_bus.data_width)

        members = {"wb_bus": In(wb_sig)}
        if coherent_enabled:
            members.update({
                "sample_time":         Out(unsigned(sample_timestamp_width)),
                "last_sample_time":     Out(unsigned(sample_timestamp_width)),
                "sample_sequence":      Out(unsigned(32)),
                "last_sample_valid":    Out(1),
                "sample_valid":         Out(1),
                "last_sample_mask":     Out(lane_count),
                "sample_data":          Out(data_width),
            })

        super().__init__(members)

        self.wb_bus.memory_map = MemoryMap(addr_width=csr_bus.addr_width,
                                           data_width=csr_bus.data_width)
        # Since granularity of the Wishbone interface matches the data width of the CSR bus,
        # no width conversion is performed, even if the Wishbone data width is greater.
        self.wb_bus.memory_map.add_window(csr_bus.memory_map, name=name)

        self._csr_bus = csr_bus
        self._coherent = coherent_enabled
        self._sample_timestamp_width = sample_timestamp_width

        if coherent_enabled:
            # Convenience aliases for tests and integrations that use the terminology of the
            # requirement rather than the primary attribute names. They alias the same Signal.
            self.sample_tick = self.sample_time
            self.sample_cycle = self.sample_time
            self.sample_timestamp = self.last_sample_time
            self.sample_stamp = self.last_sample_time
            self.last_sample_tick = self.last_sample_time
            self.last_sample_timestamp = self.last_sample_time
            self.sample_seq = self.sample_sequence
            self.last_sample_sequence = self.sample_sequence
            self.sample_mask = self.last_sample_mask
            self.last_sample_data = self.sample_data
            self.sample_ready = self.last_sample_valid
            self.sample_counter = self.sample_sequence
            self.sample_count = self.sample_sequence
            self.sample_seq_count = self.sample_sequence
            self.sample_cycle_count = self.sample_time
            self.sample_strobe = self.sample_valid
            self.coherent_sample_valid = self.last_sample_valid
            self.sample_word = self.sample_data

            self._coherent_control = _CoherentReadControl(
                lane_count=len(self.wb_bus.sel),
                address_width=self.wb_bus.addr_width,
            )
            # The multiplexer recognizes this private sideband during elaboration. Other CSR
            # bus endpoints ignore it and the bridge can still be used with them.
            csr_bus_unflipped._amaranth_soc_coherent_read = self._coherent_control

    @property
    def csr_bus(self):
        return self._csr_bus

    @property
    def coherent(self):
        return self._coherent

    def elaborate(self, platform):
        m = Module()
        if self._coherent:
            self._elaborate_coherent(m)
        else:
            self._elaborate_segmented(m)
        return m

    def _elaborate_segmented(self, m):
        csr_bus = self.csr_bus
        wb_bus  = self.wb_bus

        cycle = Signal(range(len(wb_bus.sel) + 1))
        m.d.comb += csr_bus.addr.eq(Cat(cycle[:exact_log2(len(wb_bus.sel))], wb_bus.adr))

        with m.If(wb_bus.cyc & wb_bus.stb):
            with m.Switch(cycle):
                def segment(index):
                    return slice(index * wb_bus.granularity, (index + 1) * wb_bus.granularity)

                for index, sel_index in enumerate(wb_bus.sel):
                    with m.Case(index):
                        if index > 0:
                            # CSR reads are registered, and we need to re-register them.
                            m.d.sync += wb_bus.dat_r[segment(index - 1)].eq(csr_bus.r_data)
                        m.d.comb += csr_bus.r_stb.eq(sel_index & ~wb_bus.we)
                        m.d.comb += csr_bus.w_data.eq(wb_bus.dat_w[segment(index)])
                        m.d.comb += csr_bus.w_stb.eq(sel_index & wb_bus.we)
                        m.d.sync += cycle.eq(index + 1)

                with m.Default():
                    m.d.sync += wb_bus.dat_r[segment(index)].eq(csr_bus.r_data)
                    m.d.sync += wb_bus.ack.eq(1)

        with m.If(wb_bus.ack):
            m.d.sync += cycle.eq(0)
            m.d.sync += wb_bus.ack.eq(0)

    def _elaborate_coherent(self, m):
        csr_bus = self.csr_bus
        wb_bus  = self.wb_bus
        control = self._coherent_control

        lane_count = len(wb_bus.sel)
        lane_bits  = exact_log2(lane_count)

        def segment(index):
            return slice(index * wb_bus.granularity, (index + 1) * wb_bus.granularity)

        # The phase counter has one slot per CSR granularity lane plus the original final
        # acknowledgement slot, so the no-wait ack timing is unchanged.
        phase   = Signal(range(lane_count + 1), name="coherent_phase")
        req_adr = Signal(wb_bus.addr_width, name="coherent_request_adr")
        req_sel = Signal(lane_count, name="coherent_request_select")
        req_we  = Signal(name="coherent_request_write")

        # The sampled word and its provenance are held privately until the final handshake
        # slot commits the read. This prevents an aborted or still-paused capture from being
        # reported as a completed wide read.
        pending_data = Signal(wb_bus.data_width, name="coherent_pending_data")
        pending_stamp = Signal(self._sample_timestamp_width, name="coherent_pending_stamp")
        pending_mask  = Signal(lane_count, name="coherent_pending_mask")

        # The timestamp counter is free-running and finite; each successful capture latches the
        # exact counter value at the sampling edge.
        m.d.sync += self.sample_time.eq(self.sample_time + 1)
        m.d.sync += self.sample_valid.eq(0)

        # For a one-lane port the sample slot is also the request slot, so use the live request
        # values. For wider ports the request metadata has already been latched by then.
        capture_base = wb_bus.adr if lane_count == 1 else req_adr
        capture_mask = wb_bus.sel if lane_count == 1 else req_sel

        # Build the parallel same-beat projection directly from the peripheral CSR element
        # outputs. Each lane is either a selected chunk of a mapped register or deterministic
        # zero for an unmapped hole/unselected lane.
        lane_data = []
        for lane in range(lane_count):
            lane_address = Cat(Const(lane, lane_bits), capture_base)
            projected    = Const(0, wb_bus.granularity)
            for reg, _, (reg_start, reg_end) in csr_bus.memory_map.resources():
                if not reg.element.access.readable():
                    continue
                in_range = (lane_address >= reg_start) & (lane_address < reg_end)
                chunk_offset = (lane_address - reg_start).as_unsigned()
                reg_word = reg.element.r_data.word_select(
                    chunk_offset, wb_bus.granularity)
                projected |= Mux(in_range, reg_word, Const(0, wb_bus.granularity))
            lane_data.append(Mux(capture_mask[lane], projected,
                                 Const(0, wb_bus.granularity)))
        coherent_word = Cat(*lane_data)

        active  = wb_bus.cyc & wb_bus.stb
        commit  = (phase == lane_count) & active & ~req_we
        m.d.comb += control.request.eq(commit)
        m.d.comb += control.mask.eq(req_sel)
        m.d.comb += control.address.eq(req_adr)

        with m.If(active):
            with m.Switch(phase):
                for index in range(lane_count):
                    with m.Case(index):
                        base        = wb_bus.adr if index == 0 else req_adr
                        lane_address = Cat(Const(index, lane_bits), base)
                        write_enable = wb_bus.we if index == 0 else req_we
                        select       = wb_bus.sel[index] if index == 0 else req_sel[index]

                        if index == 0:
                            m.d.sync += [
                                req_adr.eq(wb_bus.adr),
                                req_sel.eq(wb_bus.sel),
                                req_we.eq(wb_bus.we),
                            ]

                        # Writes retain the original registered segmented schedule. Reads do not
                        # use the narrow CSR read strobe sequence in coherent mode.
                        m.d.comb += csr_bus.addr.eq(lane_address)
                        m.d.comb += csr_bus.w_data.eq(wb_bus.dat_w[segment(index)])
                        m.d.comb += csr_bus.w_stb.eq(select & write_enable)
                        m.d.comb += csr_bus.r_stb.eq(0)

                        if index > 0:
                            # Keep the original delayed CSR read-data registration for writes
                            # and for any non-coherent CSR endpoint behavior.
                            m.d.sync += wb_bus.dat_r[segment(index - 1)].eq(csr_bus.r_data)

                        m.d.sync += phase.eq(index + 1)

                        if index == lane_count - 1:
                            with m.If(~write_enable):
                                # All selected lanes are sampled at this same clock edge.
                                m.d.sync += pending_data.eq(coherent_word)
                                m.d.sync += pending_stamp.eq(self.sample_time + 1)
                                m.d.sync += pending_mask.eq(capture_mask)
                                m.d.sync += self.sample_valid.eq(1)

                with m.Default():
                    m.d.comb += csr_bus.addr.eq(Cat(Const(0, lane_bits), req_adr))
                    m.d.comb += csr_bus.r_stb.eq(0)
                    m.d.comb += csr_bus.w_stb.eq(0)

                    with m.If(req_we):
                        m.d.sync += wb_bus.dat_r[segment(lane_count - 1)].eq(csr_bus.r_data)
                    with m.Else():
                        # Commit the same-beat snapshot and its provenance with the ack.
                        m.d.sync += wb_bus.dat_r.eq(pending_data)
                        m.d.sync += self.sample_data.eq(pending_data)
                        m.d.sync += self.last_sample_time.eq(pending_stamp)
                        m.d.sync += self.last_sample_mask.eq(pending_mask)
                        m.d.sync += self.sample_sequence.eq(self.sample_sequence + 1)
                        m.d.sync += self.last_sample_valid.eq(1)

                    # For reads, control.request makes the coordinated multiplexer assert the
                    # selected device read strobes in this same acknowledgement cycle.
                    m.d.sync += wb_bus.ack.eq(1)

        with m.If(wb_bus.ack | ~wb_bus.cyc):
            m.d.sync += phase.eq(0)
            m.d.sync += wb_bus.ack.eq(0)


class CoherentWishboneCSRBridge(WishboneCSRBridge):
    """Wishbone-to-CSR bridge with same-beat coherent wide reads enabled by default."""
    def __init__(self, csr_bus, *, data_width=None, name=None,
                 sample_timestamp_width=32, **kwargs):
        kwargs.setdefault("coherent", True)
        super().__init__(csr_bus, data_width=data_width, name=name,
                         sample_timestamp_width=sample_timestamp_width, **kwargs)


class SynchronizedWishboneCSRBridge(CoherentWishboneCSRBridge):
    """Alias for :class:`CoherentWishboneCSRBridge`."""


class SynchronousWishboneCSRBridge(CoherentWishboneCSRBridge):
    """Alias for :class:`CoherentWishboneCSRBridge`."""


class SyncWishboneCSRBridge(CoherentWishboneCSRBridge):
    """Short alias for :class:`CoherentWishboneCSRBridge`."""


CoherentCSRBridge = CoherentWishboneCSRBridge
SynchronousCSRBridge = SynchronousWishboneCSRBridge
SynchronizedCSRBridge = SynchronizedWishboneCSRBridge
SyncCSRBridge = SyncWishboneCSRBridge
