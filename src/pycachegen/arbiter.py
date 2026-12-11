from amaranth import Array, Module, Signal, unsigned
from amaranth.lib import wiring
from amaranth.lib.wiring import In, Out

from .cache_config import ArbitrationScheme
from .interfaces import MemoryBusSignature


class Arbiter(wiring.Component):
    def __init__(
        self,
        num_ports,
        bus_signature: MemoryBusSignature,
        arbitration_scheme: ArbitrationScheme,
    ):
        """Arbiter for MemoryBus requests.

        Each frontend port can hold one request in its own input buffer while the backend is
        busy with the request of another port. In addition to the memory bus handshake, every
        port has an explicit request lifecycle:

        - A request is **accepted** when the port is ready and the frontend asserts
          ``request_valid``. ``accepted_o_x`` pulses for one cycle at that moment.
        - An accepted request that is not served yet is **waiting**. ``waiting_o_x`` is high
          from the acceptance of a request until it is consumed or withdrawn.
        - While a waiting request has not been handed to the backend yet, it can be
          **withdrawn** by asserting ``cancel_i_x``. ``cancelable_o_x`` tells the frontend
          whether such a withdrawal is still possible. Withdrawing a buffered request clears
          its buffer slot, so the slot becomes available for the next request immediately
          (no extra idle cycle is inserted) and ``cancel_done_o_x`` pulses for one cycle. A
          request that is withdrawn in the same cycle in which it would have been accepted is
          never buffered, so it is reported as withdrawn as well.
        - Once a request has been **handed to the backend** it can no longer be withdrawn
          (``cancelable_o_x`` is 0 and ``cancel_i_x`` is ignored without any effect). The
          request stays in flight until the backend responds. ``consumed_o_x`` pulses for one
          cycle when the response is taken over into the response register of the port.
        - The response of the last consumed request (``read_data``, ``read_data_valid`` and
          ``hit_o_x``) is held in a per-port response register until the frontend starts the
          next request. Starting a new request clears that register, so a delayed response can
          never be mistaken for the result of the next request.

        ``cancel_done_o_x`` and ``consumed_o_x`` are mutually exclusive for a request: a
        request is either withdrawn before it enters service or it is served by the backend.
        Only one accepted-but-not-yet-served request is stored per port, so the state of a
        port is bounded by the number of ports and does not grow with the run time.

        Args:
            num_ports (int): Number of request ports to generate.
            bus_signature (MemoryBusSignature): Signature of the memory bus.
            arbitration_scheme (ArbitrationScheme): Fixed priority or round robin arbitration scheme.
        """
        self.num_ports = num_ports
        self.bus_signature = bus_signature
        self.arbitration_scheme = arbitration_scheme

        ports = {"be": Out(bus_signature), "hit_i": In(unsigned(1))}

        for i in range(num_ports):
            ports[f"fe_{i}"] = In(bus_signature)
            ports[f"hit_o_{i}"] = Out(unsigned(1))
            # request lifecycle of this port (see the class documentation)
            ports[f"cancel_i_{i}"] = In(unsigned(1))
            ports[f"cancelable_o_{i}"] = Out(unsigned(1))
            ports[f"cancel_done_o_{i}"] = Out(unsigned(1))
            ports[f"accepted_o_{i}"] = Out(unsigned(1))
            ports[f"waiting_o_{i}"] = Out(unsigned(1))
            ports[f"consumed_o_{i}"] = Out(unsigned(1))

        super().__init__(ports)

    def elaborate(self, platform):
        m = Module()

        num_ports = self.num_ports
        be = self.be
        hit_i = self.hit_i

        fe_interfaces = [getattr(self, f"fe_{i}") for i in range(num_ports)]
        fe_interface_array = Array(fe_interfaces)
        cancel_inputs = [getattr(self, f"cancel_i_{i}") for i in range(num_ports)]

        # One input buffer per port so that we can buffer one request per port while the BE is
        # busy with the request of another port. Only a request in this buffer can be cancelled.
        fe_buffer_address = Array(
            [Signal(self.bus_signature.address_width, name=f"fe_buffer_{i}_address") for i in range(num_ports)]
        )
        fe_buffer_write_strobe = Array(
            [Signal(self.bus_signature.bytes_per_word, name=f"fe_buffer_{i}_write_strobe") for i in range(num_ports)]
        )
        fe_buffer_write_data = Array(
            [Signal(self.bus_signature.data_width, name=f"fe_buffer_{i}_write_data") for i in range(num_ports)]
        )
        fe_buffer_flush = Array([Signal(name=f"fe_buffer_{i}_flush") for i in range(num_ports)])

        # One response register per port. It holds the response of the last request that was
        # completed by the backend until the port presents its next request.
        fe_response_data = Array(
            [Signal(self.bus_signature.data_width, name=f"fe_response_{i}_data") for i in range(num_ports)]
        )

        # Per port status registers. The vectors hold one bit per port.
        # the input buffer of the port holds a request that can still be withdrawn
        fe_buffer_valid = Signal(unsigned(num_ports), name="fe_buffer_valid")
        # the response register of the port holds a response that has not been consumed
        fe_response_valid = Signal(unsigned(num_ports), name="fe_response_valid")
        # the hit bit that belongs to the response in the response register
        fe_response_hit = Signal(unsigned(num_ports), name="fe_response_hit")
        # the port has an accepted request that was not consumed or withdrawn yet
        fe_request_waiting = Signal(unsigned(num_ports), name="fe_request_waiting")
        # the port has a request that was already handed to the backend (derived from
        # request_sent/previous_grant_index, so no own state is needed for it)
        fe_in_flight = Signal(unsigned(num_ports), name="fe_in_flight")

        # one cycle pulses that report the lifecycle events of the ports
        accepted_pulse = Signal(unsigned(num_ports), name="fe_accepted")
        consumed_pulse = Signal(unsigned(num_ports), name="fe_consumed")
        cancel_done_pulse = Signal(unsigned(num_ports), name="fe_cancel_done")

        # a valid request that may be handed to the backend in this cycle
        request_vector = Signal(unsigned(num_ports), name="fe_request_vector")
        # index of the port whose request should be sent to the BE
        grant_index = Signal(range(num_ports))
        # whether a request has been sent to the BE
        request_sent = Signal()
        # port index of the request that was sent to the BE
        previous_grant_index = Signal(range(num_ports))

        # The pulses are high for a single cycle only
        m.d.sync += [accepted_pulse.eq(0), consumed_pulse.eq(0), cancel_done_pulse.eq(0)]

        # Take over the response of the request that the backend has just completed.
        # This is the only point at which a request leaves the in flight state.
        with m.If(request_sent & be.port_ready):
            m.d.sync += [
                fe_response_data[previous_grant_index].eq(be.read_data),
                fe_response_valid.bit_select(previous_grant_index, 1).eq(be.read_data_valid),
                fe_response_hit.bit_select(previous_grant_index, 1).eq(hit_i),
                consumed_pulse.bit_select(previous_grant_index, 1).eq(1),
                fe_request_waiting.bit_select(previous_grant_index, 1).eq(0),
                # Reset request_sent. If a new request is sent in the same cycle, it is set
                # again below.
                request_sent.eq(0),
            ]

        for i in range(num_ports):
            fe_interface = fe_interfaces[i]

            m.d.comb += fe_in_flight[i].eq(request_sent & (previous_grant_index == i))
            # A cancellation is only effective while the port has not handed its request to
            # the backend. While the request is in flight the signal is ignored completely.
            cancel_effective = cancel_inputs[i] & ~fe_in_flight[i]

            # the frontend withdraws the request that it has accepted but not yet handed to
            # the backend
            m.d.comb += request_vector[i].eq(
                (fe_buffer_valid.bit_select(i, 1) | (fe_interface.request_valid & fe_interface.port_ready))
                & ~cancel_effective
            )

            # assign the response registers to the FE interface by default
            m.d.comb += [
                fe_interface.read_data.eq(fe_response_data[i]),
                fe_interface.read_data_valid.eq(fe_response_valid.bit_select(i, 1)),
                fe_interface.port_ready.eq(~fe_buffer_valid.bit_select(i, 1)),
                getattr(self, f"hit_o_{i}").eq(fe_response_hit.bit_select(i, 1)),
            ]

            with m.If(fe_in_flight[i]):
                # The request of this port is in progress at the backend, so hand out the BE
                # response directly. Its response is taken over in the cycle in which the
                # backend accepts the next request (or the request is still being processed).
                m.d.comb += [
                    fe_interface.read_data.eq(be.read_data),
                    fe_interface.read_data_valid.eq(be.read_data_valid),
                    fe_interface.port_ready.eq(be.port_ready),
                    getattr(self, f"hit_o_{i}").eq(hit_i),
                ]

            # Withdraw the buffered request of this port if the frontend cancels it while it
            # has not been handed to the backend yet.
            with m.If(cancel_effective & fe_buffer_valid.bit_select(i, 1)):
                m.d.sync += [
                    fe_buffer_valid.bit_select(i, 1).eq(0),
                    fe_request_waiting.bit_select(i, 1).eq(0),
                    cancel_done_pulse.bit_select(i, 1).eq(1),
                ]

            # Accept a request from the frontend if the input buffer is empty.
            with m.If(fe_interface.request_valid & fe_interface.port_ready):
                with m.If(cancel_effective):
                    # The frontend withdraws the request in the very cycle in which it would
                    # have been accepted. It is neither buffered nor handed to the backend, so
                    # only the withdrawal is reported.
                    m.d.sync += [
                        fe_request_waiting.bit_select(i, 1).eq(0),
                        cancel_done_pulse.bit_select(i, 1).eq(1),
                    ]
                with m.Else():
                    # Starting a new request makes the response of the previous request
                    # unavailable, so a delayed response can never be taken for the result of
                    # this request.
                    m.d.sync += [
                        fe_response_valid.bit_select(i, 1).eq(0),
                        fe_buffer_address[i].eq(fe_interface.address),
                        fe_buffer_write_strobe[i].eq(fe_interface.write_strobe),
                        fe_buffer_write_data[i].eq(fe_interface.write_data),
                        fe_buffer_flush[i].eq(fe_interface.flush),
                        fe_buffer_valid.bit_select(i, 1).eq(1),
                        fe_request_waiting.bit_select(i, 1).eq(1),
                        accepted_pulse.bit_select(i, 1).eq(1),
                    ]

            # Report the lifecycle state of this port
            m.d.comb += [
                getattr(self, f"cancelable_o_{i}").eq(fe_buffer_valid.bit_select(i, 1)),
                getattr(self, f"cancel_done_o_{i}").eq(cancel_done_pulse.bit_select(i, 1)),
                getattr(self, f"accepted_o_{i}").eq(accepted_pulse.bit_select(i, 1)),
                getattr(self, f"waiting_o_{i}").eq(fe_request_waiting.bit_select(i, 1)),
                getattr(self, f"consumed_o_{i}").eq(consumed_pulse.bit_select(i, 1)),
            ]

        with m.If(request_vector.any() & be.port_ready):
            # The BE is ready and a request is waiting. A buffered request is always older than
            # the request that the port presents right now, so it is sent first. Only if the
            # granted port has no buffered request do we hand over the one it presents now.
            with m.If(fe_buffer_valid.bit_select(grant_index, 1)):
                m.d.comb += [
                    be.address.eq(fe_buffer_address[grant_index]),
                    be.request_valid.eq(1),
                    be.write_strobe.eq(fe_buffer_write_strobe[grant_index]),
                    be.write_data.eq(fe_buffer_write_data[grant_index]),
                    be.flush.eq(fe_buffer_flush[grant_index]),
                ]
            with m.Else():
                m.d.comb += [
                    be.address.eq(fe_interface_array[grant_index].address),
                    be.request_valid.eq(fe_interface_array[grant_index].request_valid),
                    be.write_strobe.eq(fe_interface_array[grant_index].write_strobe),
                    be.write_data.eq(fe_interface_array[grant_index].write_data),
                    be.flush.eq(fe_interface_array[grant_index].flush),
                ]

            # Remember which port owns the request that is now in service and free its buffer
            # slot. The slot can be reused by the next request immediately, so withdrawing or
            # serving a request does not insert an extra idle cycle.
            m.d.sync += [
                request_sent.eq(1),
                previous_grant_index.eq(grant_index),
                fe_buffer_valid.bit_select(grant_index, 1).eq(0),
            ]

        if self.arbitration_scheme == ArbitrationScheme.PRIORITY:
            # Simply priority encode the request vector
            # so that each port has a static priority
            for i in reversed(range(num_ports)):
                with m.If(request_vector[i]):
                    m.d.comb += grant_index.eq(i)
        elif self.arbitration_scheme == ArbitrationScheme.ROUND_ROBIN:
            # Round robin scheme is basically a priority encoding where
            # the port that sent the last request always has the lowest priority

            # priority encode the normal request vector
            request_vector_enc = Signal(range(num_ports))
            for i in reversed(range(num_ports)):
                with m.If(request_vector[i]):
                    m.d.comb += request_vector_enc.eq(i)

            # Create a replicate of the request vector but where the bits
            # up to the previous request (inclusive) are zeroed
            round_robin_mask = Signal(unsigned(num_ports))
            m.d.comb += round_robin_mask.eq(~((1 << (previous_grant_index + 1)) - 1))
            masked_request_vector = Signal(unsigned(num_ports))
            m.d.comb += masked_request_vector.eq(request_vector & round_robin_mask)
            # priority encode this masked vector as well
            masked_request_vector_enc = Signal(range(num_ports))
            for i in reversed(range(num_ports)):
                with m.If(masked_request_vector[i]):
                    m.d.comb += masked_request_vector_enc.eq(i)

            # now determine the grant index
            # if the masked request vector is 0, we may also consider masked bits
            # else only consider the non-masked bits
            with m.If(masked_request_vector == 0):
                m.d.comb += grant_index.eq(request_vector_enc)
            with m.Else():
                m.d.comb += grant_index.eq(masked_request_vector_enc)

        return m
