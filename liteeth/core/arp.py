#
# This file is part of LiteEth.
#
# Copyright (c) 2015-2023 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

from functools import reduce
from operator import or_

from litex.gen import *
from litex.gen.genlib.misc import WaitTimer

from liteeth.common import *
from litex.soc.interconnect.packet import Depacketizer, Packetizer

# ARP Layouts --------------------------------------------------------------------------------------

_arp_table_layout = [
        ("reply",        1),
        ("request",      1),
        ("ip_address",  32),
        ("mac_address", 48)
    ]

# ARP TX -------------------------------------------------------------------------------------------

class LiteEthARPPacketizer(Packetizer):
    def __init__(self, dw=8):
        Packetizer.__init__(self,
            eth_arp_description(dw),
            eth_mac_description(dw),
            arp_header
        )


class LiteEthARPTX(LiteXModule):
    def __init__(self, mac_address, ip_address, dw=8):
        self.sink   = sink   = stream.Endpoint(_arp_table_layout)
        self.source = source = stream.Endpoint(eth_mac_description(dw))

        # # #

        packet_length  = max(arp_header.length, arp_min_length)
        payload_length = packet_length - arp_header.length
        payload_words  = (payload_length + dw//8 - 1)//(dw//8)
        counter        = Signal(max=max(payload_words, 2), reset_less=True)

        self.packetizer = packetizer = LiteEthARPPacketizer(dw)

        self.fsm = fsm = FSM(reset_state="IDLE")
        fsm.act("IDLE",
            NextValue(counter, 0),
            If(sink.valid,
                NextState("SEND")
            )
        )
        self.comb += [
            packetizer.sink.last.eq(counter == (payload_words - 1)),
            packetizer.sink.be.eq(Mux(packetizer.sink.last,
                (1 << ((payload_length - 1) % (dw//8) + 1)) - 1,
                (1 << (dw//8)) - 1)),
            packetizer.sink.hwtype.eq(arp_hwtype_ethernet),
            packetizer.sink.proto.eq(arp_proto_ip),
            packetizer.sink.hwsize.eq(6),
            packetizer.sink.protosize.eq(4),
            packetizer.sink.sender_mac.eq(mac_address),
            packetizer.sink.sender_ip.eq(ip_address),
            packetizer.sink.target_ip.eq(sink.ip_address),
            If(sink.reply,
                packetizer.sink.opcode.eq(arp_opcode_reply),
                packetizer.sink.target_mac.eq(sink.mac_address),
            ).Elif(sink.request,
                packetizer.sink.opcode.eq(arp_opcode_request),
                packetizer.sink.target_mac.eq(bcast_mac_address),
            )
        ]
        self.comb += [
            packetizer.source.connect(source, omit={"valid", "ready"}),
            source.target_mac.eq(packetizer.sink.target_mac),
            source.sender_mac.eq(mac_address),
            source.ethernet_type.eq(ethernet_type_arp),
        ]
        fsm.act("SEND",
            packetizer.sink.valid.eq(1),
            packetizer.source.connect(source, keep={"valid", "ready"}),
            If(packetizer.sink.valid & packetizer.sink.ready,
                NextValue(counter, counter + 1),
            ),
            If(source.valid & source.ready,
                If(source.last,
                    sink.ready.eq(1),
                    NextState("IDLE")
                )
            )
        )

# ARP RX -------------------------------------------------------------------------------------------

class LiteEthARPDepacketizer(Depacketizer):
    def __init__(self, dw=8):
        Depacketizer.__init__(self,
            eth_mac_description(dw),
            eth_arp_description(dw),
            arp_header
        )


class LiteEthARPRX(LiteXModule):
    def __init__(self, mac_address, ip_address, dw=8):
        self.sink   = sink   = stream.Endpoint(eth_mac_description(dw))
        self.source = source = stream.Endpoint(_arp_table_layout)

        # # #

        self.depacketizer = depacketizer = LiteEthARPDepacketizer(dw)
        self.comb += sink.connect(depacketizer.sink)

        self.fsm = fsm = FSM(reset_state="IDLE")
        fsm.act("IDLE",
            depacketizer.source.ready.eq(1),
            If(depacketizer.source.valid,
                depacketizer.source.ready.eq(0),
                NextState("CHECK")
            )
        )
        valid = Signal(reset_less=True)
        self.sync += valid.eq(
            depacketizer.source.valid &
            (depacketizer.source.hwtype    == arp_hwtype_ethernet) &
            (depacketizer.source.proto     == arp_proto_ip) &
            (depacketizer.source.hwsize    == 6) &
            (depacketizer.source.protosize == 4) &
            (depacketizer.source.target_ip == ip_address)
        )
        reply   = Signal()
        request = Signal()
        self.comb += Case(depacketizer.source.opcode, {
            arp_opcode_request : [request.eq(1)],
            arp_opcode_reply   : [reply.eq(1)],
            "default"          : []
        })
        self.comb += [
            source.ip_address.eq(depacketizer.source.sender_ip),
            source.mac_address.eq(depacketizer.source.sender_mac)
        ]
        fsm.act("CHECK",
            If(valid,
                source.valid.eq(1),
                source.reply.eq(reply),
                source.request.eq(request)
            ),
            NextState("TERMINATE")
        ),
        fsm.act("TERMINATE",
            depacketizer.source.ready.eq(1),
            If(depacketizer.source.valid & depacketizer.source.last,
                NextState("IDLE")
            )
        )

# ARP Cache ----------------------------------------------------------------------------------------

class LiteEthARPCache(LiteXModule):
    def __init__(self, entries, clk_freq, identity_width=8):
        # Update interface.
        self.update = stream.Endpoint([("ip_address", 32), ("mac_address", 48)])

        # Request/Response interface.
        self.request  = stream.Endpoint([("ip_address", 32)])
        self.response = stream.Endpoint([("mac_address", 48), ("error", 1)])

        # Enable.
        self.enable       = Signal(reset=1)
        self.clear_enable = Signal(reset=1)

        # Explicit entry maintenance and independently observable identity.
        entries = max(entries, 2)
        entry_bits = max(log2_int(entries, need_pow2=False), 1)
        identity_width = max(identity_width, entry_bits + 1)
        self.invalidate = stream.Endpoint([("entry", entry_bits)])
        self.entry_valid       = Signal(entries)
        self.entry_generation  = Signal(entries * identity_width)
        self.entry_ip_addresses  = Signal(entries * 32)
        self.entry_mac_addresses = Signal(entries * 48)
        self.response_entry    = Signal(entry_bits)
        self.response_identity = Signal(identity_width)
        self.update_accepted     = Signal()
        self.request_accepted    = Signal()
        self.invalidate_accepted = Signal()

        # Clear Timer: clears the table after 1s in IDLE (each lookup/update restarts it).
        self.clear_timer = WaitTimer(1e-0*clk_freq)

        # # #

        valid         = [Signal(reset=0) for _ in range(entries)]
        ip_addresses  = [Signal(32) for _ in range(entries)]
        mac_addresses = [Signal(48) for _ in range(entries)]
        generations   = [Signal(identity_width, reset=0) for _ in range(entries)]
        update_count  = Signal(max=entries)
        self.update_count = update_count

        update_accept     = self.update.valid & self.update.ready
        request_accept    = self.request.valid & self.request.ready
        invalidate_accept = self.invalidate.valid & self.invalidate.ready

        clear_fsm = FSM(reset_state="IDLE")
        self.clear_fsm = clear_fsm
        clear_busy = clear_fsm.ongoing("CLEAR")
        self.clear_busy = clear_busy
        clear_fsm.act("IDLE",
            If(self.clear_timer.done &
               ~(update_accept | request_accept | invalidate_accept),
                NextState("CLEAR")
            )
        )
        clear_fsm.act("CLEAR", NextState("IDLE"))

        self.comb += [
            self.update.ready.eq(self.enable & ~clear_busy),
            self.request.ready.eq(self.enable),
            self.invalidate.ready.eq(self.enable & ~clear_busy),
            self.update_accepted.eq(update_accept),
            self.request_accepted.eq(request_accept),
            self.invalidate_accepted.eq(invalidate_accept),
            self.clear_timer.wait.eq(
                self.clear_enable & clear_fsm.ongoing("IDLE") &
                ~(update_accept | request_accept | invalidate_accept)
            ),
            self.entry_valid.eq(Cat(*valid)),
            self.entry_generation.eq(Cat(*generations)),
            self.entry_ip_addresses.eq(Cat(*ip_addresses)),
            self.entry_mac_addresses.eq(Cat(*mac_addresses)),
        ]

        matches = []
        effective_mac_addresses = []
        effective_generations = []
        for index in range(entries):
            update_here = update_accept & (update_count == index)
            invalidate_here = (invalidate_accept &
                               (self.invalidate.entry == index) &
                               (self.invalidate.entry < entries))

            effective_valid = Mux(update_here, 1, Mux(invalidate_here, 0, valid[index]))
            effective_ip = Mux(update_here, self.update.ip_address, ip_addresses[index])
            effective_mac = Mux(update_here, self.update.mac_address, mac_addresses[index])
            effective_generation = Mux(
                update_here, generations[index] + 1,
                Mux(invalidate_here, generations[index] + 1, generations[index])
            )

            matches.append(effective_valid & (effective_ip == self.request.ip_address))
            effective_mac_addresses.append(effective_mac)
            effective_generations.append(effective_generation)

        def priority_value(values, default):
            result = default
            for index in reversed(range(entries)):
                result = Mux(matches[index], values[index], result)
            return result

        lookup_hit = Signal()
        lookup_entry = Signal(entry_bits)
        lookup_mac_address = Signal(48)
        lookup_identity = Signal(identity_width)
        self.comb += [
            lookup_hit.eq(reduce(or_, matches)),
            lookup_entry.eq(priority_value(list(range(entries)), 0)),
            lookup_mac_address.eq(priority_value(effective_mac_addresses, 0)),
            lookup_identity.eq(priority_value(effective_generations, 0)),
        ]

        self.sync += If(update_accept,
            If(update_count == (entries - 1),
                update_count.eq(0)
            ).Else(
                update_count.eq(update_count + 1)
            )
        )

        for index in range(entries):
            update_here = update_accept & (update_count == index)
            invalidate_here = (invalidate_accept &
                               (self.invalidate.entry == index) &
                               (self.invalidate.entry < entries))
            self.sync += If(update_here,
                valid[index].eq(1),
                ip_addresses[index].eq(self.update.ip_address),
                mac_addresses[index].eq(self.update.mac_address),
                generations[index].eq(generations[index] + 1)
            ).Elif(invalidate_here,
                valid[index].eq(0),
                generations[index].eq(generations[index] + 1)
            )
            self.sync += If(clear_busy,
                valid[index].eq(0),
                generations[index].eq(0)
            )

        self.sync += [
            self.response.valid.eq(request_accept),
            If(request_accept,
                self.response.mac_address.eq(lookup_mac_address),
                self.response.error.eq(~lookup_hit),
                self.response_entry.eq(lookup_entry),
                self.response_identity.eq(lookup_identity),
            )
        ]

# ARP Table ----------------------------------------------------------------------------------------

class LiteEthARPTable(LiteXModule):
    def __init__(self, clk_freq, entries=1, max_requests=8):
        self.sink   = sink   = stream.Endpoint(_arp_table_layout)  # from arp_rx
        self.source = source = stream.Endpoint(_arp_table_layout)  # to arp_tx

        # Request/Response interface
        self.request  = request  = stream.Endpoint(arp_table_request_layout)
        self.response = response = stream.Endpoint(arp_table_response_layout)

        # # #

        request_pending    = Signal()
        request_counter    = Signal(max=max_requests + 1)
        request_ip_address = Signal(32, reset_less=True)

        self.request_timer = WaitTimer(100e-3*clk_freq)
        self.comb += self.request_timer.wait.eq(request_pending & ~self.request_timer.done)

        self.cache = cache = LiteEthARPCache(entries=entries, clk_freq=clk_freq)
        self.invalidate = cache.invalidate

        self.fsm = fsm = FSM(reset_state="IDLE")
        fsm.act("IDLE",
            # Note: for simplicicy, if ARP table is busy response from arp_rx is lost. This is
            # compensated by the protocol (retries)
            If(sink.valid & sink.request,
                NextState("SEND_REPLY")
            ).Elif(sink.valid & sink.reply,
                NextState("UPDATE_TABLE"),
            ).Elif(request.valid,
                NextState("CHECK_TABLE")
            ).Elif(self.request_timer.done,
                NextState("CHECK_REQUEST")
            )
        )
        fsm.act("SEND_REPLY",
            source.valid.eq(1),
            source.reply.eq(1),
            source.ip_address.eq(sink.ip_address),
            source.mac_address.eq(sink.mac_address),
            If(source.ready,
                NextState("IDLE")
            )
        )
        fsm.act("UPDATE_TABLE",
            If(request_pending & (request_ip_address == sink.ip_address),
                cache.update.valid.eq(1),
                cache.update.ip_address.eq(sink.ip_address),
                cache.update.mac_address.eq(sink.mac_address),
                If(cache.update.ready,
                    NextValue(request_pending, 0),
                    NextValue(response.mac_address, sink.mac_address),
                    NextState("PRESENT_RESPONSE")
                )
            ).Else(
                NextState("IDLE")
            )
        )
        fsm.act("CHECK_REQUEST",
            # Fail once max_requests requests have been sent without a reply.
            If(request_counter == max_requests,
                NextValue(response.failed, 1),
                NextValue(request_counter, 0),
                NextValue(request_pending, 0),
                NextState("PRESENT_RESPONSE")
            ).Else(
                NextState("SEND_REQUEST")
            )
        )
        fsm.act("CHECK_TABLE",
            cache.request.valid.eq(1),
            cache.request.ip_address.eq(request.ip_address),
            If(cache.response.valid,
                request.ready.eq(1),
                If(cache.response.error,
                    NextValue(request_counter, 0),
                    NextValue(request_pending, 1),
                    NextValue(request_ip_address, request.ip_address),
                    NextState("SEND_REQUEST")
                ).Else(
                    NextValue(response.mac_address, cache.response.mac_address),
                    NextState("PRESENT_RESPONSE"),
                )
            )
        )
        fsm.act("SEND_REQUEST",
            source.valid.eq(1),
            source.request.eq(1),
            source.ip_address.eq(request_ip_address),
            If(source.ready,
                NextValue(request_counter, request_counter + 1),
                NextState("IDLE")
            )
        )
        fsm.act("PRESENT_RESPONSE",
            response.valid.eq(1),
            If(response.ready,
                NextValue(response.failed, 0),
                NextState("IDLE")
            )
        )

# ARP ----------------------------------------------------------------------------------------------

class LiteEthARP(LiteXModule):
    def __init__(self, mac, mac_address, ip_address, clk_freq, entries=1, dw=8):
        self.tx    = tx    = LiteEthARPTX(mac_address, ip_address, dw)
        self.rx    = rx    = LiteEthARPRX(mac_address, ip_address, dw)
        self.table = table = LiteEthARPTable(clk_freq, entries=entries)
        self.invalidate = table.invalidate
        self.comb += [
            rx.source.connect(table.sink),
            table.source.connect(tx.sink)
        ]
        mac_port = mac.crossbar.get_port(ethernet_type_arp, dw=dw)
        self.comb += [
            tx.source.connect(mac_port.sink),
            mac_port.source.connect(rx.sink)
        ]
