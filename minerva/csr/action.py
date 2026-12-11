from amaranth import *
from amaranth.lib.wiring import In, Out

from .reg import FieldAction


__all__ = ["WPRI", "WARL", "WLRL"]


class WPRI(FieldAction):
    def __init__(self, shape):
        super().__init__(shape, access="wpri")

    def elaborate(self, platform):
        return Module()


class _WxRL(FieldAction):
    # When set (WLRL), the field exposes a ``w_legal`` input that tells whether the software
    # write value is one of the encodings currently supported. WARL fields always accept the
    # (possibly normalized) software value and so do not need it.
    _legal_port = False

    def __init__(self, shape, *, access, init=0):
        self._storage = Signal(shape, init=init)
        self._init    = init

        members = {
            "x_data": Out(shape),

            "m_data": Out(shape),
            "m_rdy":  In(1, init=1),

            "w_data": In(shape),
            "w_en":   In(1),
        }
        if self._legal_port:
            # Driven by the surrounding logic: 1 when ``port.w_wp_data`` is a supported
            # encoding under the current conditions, 0 otherwise.
            members["w_legal"] = In(1)

        super().__init__(shape, access=access, members=members)

    @property
    def init(self):
        return self._init

    def _sw_write_en(self):
        # A software write reaches the storage only when it is actually committed
        # (``w_wp_en``) and, for WLRL fields, when its encoding is supported. An unsupported
        # or condition-constrained value never produces a write, leaving the storage untouched
        # and generating no write-completion evidence.
        sw_we = self.port.w_wp_en
        if self._legal_port:
            sw_we = sw_we & self.w_legal
        return sw_we

    @property
    def _write_en(self):
        # Single arbitration point. A hardware update (``w_en``) and a software write
        # (``w_wp_en``) can be requested on the same clock edge. The hardware update has
        # precedence; a simultaneously requested software write is dropped. Both the storage
        # update and the execution report are derived from this expression, which keeps the
        # effective value, the visible write mask and the report consistent.
        return self.w_en | self._sw_write_en()

    @property
    def _write_data(self):
        # The data of the update that truly reaches the storage. When both requests coincide the
        # hardware value wins, matching ``_write_en``.
        return Mux(self.w_en, self.w_data, self.port.w_wp_data)

    @property
    def w_rvfi_wmask(self):
        # The visible write mask follows the single, arbitrated write enable, so the report
        # always matches the update that truly reaches the storage. It is a pure combinational
        # expression: no history is kept, so repeated equal writes and long idle waits do not
        # grow the hardware state.
        return self._write_en.replicate(Value.cast(self.port.w_wp_data).shape().width)

    @property
    def w_rvfi_wdata(self):
        return self._write_data

    def elaborate(self, platform):
        m = Module()

        m.d.comb += [
            self.x_data.eq(self._storage),
            self.port.x_rp_data.eq(self._storage),
        ]
        m.d.comb += [
            self.m_data.eq(self.port.m_wp_data),
        ]
        # ``m_wp_rdy`` tells whether a software write would be accepted. Besides the surrounding
        # logic's own readiness (``m_rdy``, used for read-only fields), a WLRL field also reports
        # not-ready when the requested encoding is unsupported. The register bank turns this into
        # ``m_wp_err``, giving software and observation tools the same conclusion as the storage,
        # which keeps its previous value.
        m_rdy = self.m_rdy
        if self._legal_port:
            m_rdy = m_rdy & self.w_legal
        m.d.comb += self.port.m_wp_rdy.eq(m_rdy)

        with m.If(self._write_en):
            m.d.sync += self._storage.eq(self._write_data)

        return m


class WARL(_WxRL):
    def __init__(self, shape, *, init=0):
        super().__init__(shape, access="warl", init=init)


class WLRL(_WxRL):
    # Write-any values are only retained when they encode a currently supported value, as
    # indicated through ``w_legal``. Any other (reserved) encoding is rejected: the storage keeps
    # its previous value and the field reports ``m_wp_rdy == 0`` (surfacing as ``m_wp_err``).
    _legal_port = True

    def __init__(self, shape, *, init=0):
        super().__init__(shape, access="wlrl", init=init)
