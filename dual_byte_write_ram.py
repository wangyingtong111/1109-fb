"""Synthesizable dual byte-write RAM with deterministic collision handling.

The memory has two synchronous write ports (with byte-enable granularity) and
two synchronous read ports. The two write ports may target the same row in the
same clock cycle without requiring any external mutual exclusion:

* Byte lanes that only one write port enables take that port's byte.
* A byte lane enabled by both ports is resolved *deterministically*: write
  port ``b`` wins over write port ``a`` (fixed, documented priority).
* Byte lanes enabled by neither port keep the previously stored value.

The two read ports differ in transparency:

* ``r_old`` is non-transparent (read-before-write): on a read enable it
  returns the row content as it was immediately before the active edge, even
  if a write port updates that row in the same cycle.
* ``r_new`` is transparent (write-after-read / write-first): on a read enable
  it returns the post-write value, i.e. a same-cycle write to the addressed
  row is forwarded, including the resolved collision value.

Both read ports hold their last output while their read enable is low, which
is the standard synchronous RAM retention rule.

A single :class:`amaranth.lib.memory.Memory` backs every read port, so adding
readers never duplicates the storage array.
"""

from amaranth import Module, Signal
from amaranth.lib import wiring
from amaranth.lib.wiring import In, Out
from amaranth.lib.memory import Memory
from amaranth.utils import ceil_log2


__all__ = ["DualByteWriteRAM"]


class DualByteWriteRAM(wiring.Component):
    """2-write / 2-read RAM with byte enables and fixed write priority.

    Parameters
    ----------
    width : int
        Width of a memory row in bits. Must be a multiple of ``granularity``.
    depth : int
        Number of rows. May be any positive integer, including an odd depth;
    """

    def __init__(self, *, width=32, depth=8, granularity=8, init=None):
        if width <= 0:
            raise ValueError("width must be positive")
        if depth <= 0:
            raise ValueError("depth must be positive")
        if width % granularity != 0:
            raise ValueError("width must be a multiple of granularity")

        self._width = width
        self._depth = depth
        self._granularity = granularity
        self._byte_count = width // granularity
        addr_width = ceil_log2(depth)

        if init is None:
            init = [0] * depth

        members = {
            # Write port a (lower priority on a byte-lane collision).
            "w_a_addr": In(addr_width),
            "w_a_en":   In(self._byte_count),
            "w_a_data": In(width),
            # Write port b (higher priority on a byte-lane collision).
            "w_b_addr": In(addr_width),
            "w_b_en":   In(self._byte_count),
            "w_b_data": In(width),
            # Non-transparent read port: returns pre-write row content.
            "r_old_addr": In(addr_width),
            "r_old_en":   In(1),
            "r_old_data": Out(width),
            # Transparent read port: returns same-cycle (post-write) content.
            "r_new_addr": In(addr_width),
            "r_new_en":   In(1),
            "r_new_data": Out(width),
        }
        super().__init__(members)

        self._memory = Memory(
            shape=width, depth=depth, init=init,
        )

    @property
    def width(self):
        return self._width

    @property
    def depth(self):
        return self._depth

    @property
    def granularity(self):
        return self._granularity

    def elaborate(self, platform):
        m = Module()
        m.submodules.memory = self._memory

        byte_count = self._byte_count
        granularity = self._granularity

        # --- Write side -----------------------------------------------------
        # Keep two native write ports so that two *different* rows (e.g.
        # adjacent addresses) written in the same cycle both update, instead
        # of being merged into a single access. Same-row, same-byte collisions
        # are made deterministic by gating the lower-priority port a lane.
        wp_a = self._memory.write_port(granularity=granularity)
        wp_b = self._memory.write_port(granularity=granularity)

        m.d.comb += [
            wp_b.addr.eq(self.w_b_addr),
            wp_b.data.eq(self.w_b_data),
            wp_b.en.eq(self.w_b_en),
            wp_a.addr.eq(self.w_a_addr),
            wp_a.data.eq(self.w_a_data),
        ]

        # Port b has fixed priority on a shared byte lane. When both ports
        # target the same row, mask every lane of port a that port b also
        # drives, so exactly one enable reaches that memory byte lane.
        same_row = Signal()
        m.d.comb += same_row.eq(self.w_a_addr == self.w_b_addr)

        for lane in range(byte_count):
            m.d.comb += wp_a.en[lane].eq(
                self.w_a_en[lane] & ~(same_row & self.w_b_en[lane])
            )

        # --- Read side: one shared storage array, two logical views --------
        # Non-transparent read: returns the pre-write row content and holds
        # its output while r_old_en is low (native synchronous retention).
        rp_old = self._memory.read_port(transparent_for=())
        m.d.comb += [
            rp_old.addr.eq(self.r_old_addr),
            rp_old.en.eq(self.r_old_en),
            self.r_old_data.eq(rp_old.data),
        ]

        # Transparent read: a same-cycle write to the addressed row is
        # forwarded. Both write ports are in the transparency set, in priority
        # order, so a colliding byte shows port b's resolved value. It shares
        # the same storage array and holds while r_new_en is low.
        rp_new = self._memory.read_port(transparent_for=[wp_a, wp_b])
        m.d.comb += [
            rp_new.addr.eq(self.r_new_addr),
            rp_new.en.eq(self.r_new_en),
            self.r_new_data.eq(rp_new.data),
        ]

        return m
