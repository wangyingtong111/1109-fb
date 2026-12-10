import random
import subprocess
import tempfile
import unittest
from pathlib import Path

from migen import *
from migen.sim import passive, run_simulation

from liteeth.core.arp import LiteEthARPCache, LiteEthARPTable
from test.rtl_helpers import rtl_available, run_iverilog


IP_A = 0x0A000001
IP_B = 0x0A000002
IP_C = 0x0A000003
IP_A2 = 0x0A00000A
MAC_A = 0x020000000001
MAC_B = 0x020000000002
MAC_C = 0x020000000003
MAC_A2 = 0x02000000000A


def icarus_available():
    if not rtl_available:
        return False
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / "smoke.v"
        source.write_text("module smoke; endmodule\n")
        result = subprocess.run(
            ["iverilog", "-g2012", "-o", str(Path(directory) / "smoke"), str(source)],
            cwd=directory, capture_output=True, text=True, timeout=30,
        )
        return result.returncode == 0


def update_entry(dut, ip_address, mac_address):
    yield dut.update.valid.eq(1)
    yield dut.update.ip_address.eq(ip_address)
    yield dut.update.mac_address.eq(mac_address)
    yield
    for _ in range(32):
        if (yield dut.update.ready):
            break
        yield
    else:
        raise AssertionError("ARP cache update was not accepted")
    yield dut.update.valid.eq(0)
    yield


def invalidate_entry(dut, entry):
    yield dut.invalidate.valid.eq(1)
    yield dut.invalidate.entry.eq(entry)
    yield
    for _ in range(32):
        if (yield dut.invalidate.ready):
            break
        yield
    else:
        raise AssertionError("ARP cache invalidation was not accepted")
    yield dut.invalidate.valid.eq(0)
    yield


def lookup_entry(dut, ip_address, results):
    yield dut.request.valid.eq(1)
    yield dut.request.ip_address.eq(ip_address)
    yield
    for _ in range(32):
        if (yield dut.request_accepted):
            break
        yield
    else:
        raise AssertionError("ARP cache lookup was not accepted")
    yield dut.request.valid.eq(0)
    for _ in range(32):
        if (yield dut.response.valid):
            results.append((
                (yield dut.response.error),
                (yield dut.response.mac_address),
                (yield dut.response_entry),
                (yield dut.response_identity),
            ))
            break
        yield
    else:
        raise AssertionError("ARP cache lookup did not respond")
    yield


def table_lookup(table, ip_address, results):
    yield table.request.valid.eq(1)
    yield table.request.ip_address.eq(ip_address)
    yield
    for _ in range(128):
        if (yield table.request.ready):
            break
        yield
    else:
        raise AssertionError("ARP table request was not accepted")
    yield table.request.valid.eq(0)
    for _ in range(300):
        if (yield table.response.valid):
            results.append((
                (yield table.response.failed),
                (yield table.response.mac_address),
            ))
            break
        yield
    else:
        raise AssertionError("ARP table did not respond")
    yield


class TestARPCacheHardening(unittest.TestCase):
    def test_revoked_slot_reuse_has_no_stale_marker(self):
        dut = LiteEthARPCache(entries=2, clk_freq=100e6)
        results = []

        def generator():
            yield dut.clear_enable.eq(0)
            yield dut.response.ready.eq(1)
            for _ in range(4):
                yield

            yield from update_entry(dut, IP_A, MAC_A)
            yield from update_entry(dut, IP_B, MAC_B)
            yield from lookup_entry(dut, IP_A, results)
            yield from lookup_entry(dut, IP_B, results)

            yield from invalidate_entry(dut, 0)
            yield
            self.assertEqual((yield dut.entry_valid), 0b10)

            yield from lookup_entry(dut, IP_A, results)
            yield from update_entry(dut, IP_C, MAC_C)
            yield
            self.assertEqual((yield dut.entry_valid), 0b11)

            yield from lookup_entry(dut, IP_C, results)
            yield from lookup_entry(dut, IP_A, results)
            yield from lookup_entry(dut, IP_B, results)

        run_simulation(dut, generator())

        self.assertEqual(results[0], (0, MAC_A, 0, 1))
        self.assertEqual(results[1], (0, MAC_B, 1, 1))
        self.assertEqual(results[2], (1, 0, 0, 0))
        self.assertEqual(results[3], (0, MAC_C, 0, 3))
        self.assertEqual(results[4], (1, 0, 0, 0))
        self.assertEqual(results[5], (0, MAC_B, 1, 1))

    def test_refresh_and_read_same_cycle_keep_other_entry(self):
        dut = LiteEthARPCache(entries=4, clk_freq=100e6)
        results = []

        def generator():
            yield dut.clear_enable.eq(0)
            yield dut.response.ready.eq(1)
            for _ in range(4):
                yield

            for ip, mac in [
                (IP_A, MAC_A), (IP_B, MAC_B),
                (IP_C, MAC_C), (0x0A000004, 0x020000000004),
            ]:
                yield from update_entry(dut, ip, mac)

            # Refresh slot 0 and read the still-valid slot 1 in the same beat.
            yield dut.update.valid.eq(1)
            yield dut.update.ip_address.eq(IP_A2)
            yield dut.update.mac_address.eq(MAC_A2)
            yield dut.request.valid.eq(1)
            yield dut.request.ip_address.eq(IP_B)
            yield
            update_accepted = yield dut.update_accepted
            request_accepted = yield dut.request_accepted
            self.assertTrue(update_accepted)
            self.assertTrue(request_accepted)
            yield dut.update.valid.eq(0)
            yield dut.request.valid.eq(0)
            for _ in range(32):
                if (yield dut.response.valid):
                    results.append((
                        (yield dut.response.error),
                        (yield dut.response.mac_address),
                        (yield dut.response_entry),
                        (yield dut.response_identity),
                    ))
                    break
                yield
            else:
                raise AssertionError("Concurrent refresh/read did not respond")
            yield

            yield from lookup_entry(dut, IP_A2, results)

            # Revoke slot 0 and read its former address in the same beat.
            yield dut.invalidate.valid.eq(1)
            yield dut.invalidate.entry.eq(0)
            yield dut.request.valid.eq(1)
            yield dut.request.ip_address.eq(IP_A2)
            yield
            invalidate_accepted = yield dut.invalidate_accepted
            request_accepted = yield dut.request_accepted
            self.assertTrue(invalidate_accepted)
            self.assertTrue(request_accepted)
            yield dut.invalidate.valid.eq(0)
            yield dut.request.valid.eq(0)
            for _ in range(32):
                if (yield dut.response.valid):
                    results.append((
                        (yield dut.response.error),
                        (yield dut.response.mac_address),
                        (yield dut.response_entry),
                        (yield dut.response_identity),
                    ))
                    break
                yield
            else:
                raise AssertionError("Concurrent invalidation/read did not respond")
            yield

            yield from lookup_entry(dut, IP_B, results)
            yield from lookup_entry(dut, IP_C, results)

        run_simulation(dut, generator())

        self.assertEqual(results[0], (0, MAC_B, 1, 1))
        self.assertEqual(results[1], (0, MAC_A2, 0, 2))
        self.assertEqual(results[2], (1, 0, 0, 0))
        self.assertEqual(results[3], (0, MAC_B, 1, 1))
        self.assertEqual(results[4], (0, MAC_C, 2, 1))

    def test_back_to_back_stable_hits(self):
        dut = LiteEthARPCache(entries=4, clk_freq=100e6)
        requests = [IP_A, IP_B, IP_C, 0x0A000004, IP_A]
        expected_macs = [MAC_A, MAC_B, MAC_C, 0x020000000004, MAC_A]
        responses = []

        @passive
        def monitor():
            while True:
                yield
                if (yield dut.response.valid):
                    responses.append((
                        (yield dut.response.error),
                        (yield dut.response.mac_address),
                        (yield dut.response_entry),
                        (yield dut.response_identity),
                    ))

        def generator():
            yield dut.clear_enable.eq(0)
            yield dut.response.ready.eq(1)
            for _ in range(4):
                yield
            for index, (ip, mac) in enumerate(zip(requests[:4], expected_macs[:4])):
                yield from update_entry(dut, ip, mac)

            for ip in requests:
                yield dut.request.valid.eq(1)
                yield dut.request.ip_address.eq(ip)
                yield
            yield dut.request.valid.eq(0)

            for _ in range(64):
                if len(responses) == len(requests):
                    break
                yield
            else:
                raise AssertionError("Missing back-to-back responses")

        run_simulation(dut, [generator(), monitor()])
        self.assertEqual(responses, [
            (0, mac, entry, 1)
            for entry, mac in zip([0, 1, 2, 3, 0], expected_macs)
        ])

    def test_disabled_cycles_are_observable_and_recover(self):
        dut = LiteEthARPCache(entries=2, clk_freq=100e6)
        results = []

        def generator():
            yield dut.clear_enable.eq(0)
            for _ in range(4):
                yield

            yield dut.enable.eq(0)
            yield
            yield dut.request.valid.eq(1)
            yield dut.request.ip_address.eq(IP_A)
            yield
            for _ in range(10):
                self.assertEqual((yield dut.response.valid), 0)
                yield
            self.assertEqual((yield dut.request.ready), 0)
            self.assertEqual((yield dut.request_accepted), 0)
            yield dut.request.valid.eq(0)
            yield

            yield dut.enable.eq(1)
            yield from update_entry(dut, IP_A, MAC_A)
            yield from lookup_entry(dut, IP_A, results)

        run_simulation(dut, generator())
        self.assertEqual(results, [(0, MAC_A, 0, 1)])

    def test_randomized_maintenance_matches_model(self):
        rng = random.Random(77007)
        addresses = [0x0A000000 + index for index in range(12)]
        for entries in [2, 3, 4, 5, 7]:
            with self.subTest(entries=entries):
                dut = LiteEthARPCache(entries=entries, clk_freq=100e6)
                results = []
                model = [{"valid": False, "ip": 0, "mac": 0, "generation": 0}
                         for _ in range(entries)]
                pointer = 0
                lookup_count = 0

                def generator():
                    nonlocal pointer, lookup_count
                    yield dut.clear_enable.eq(0)
                    yield dut.response.ready.eq(1)
                    for _ in range(4):
                        yield

                    for step in range(160):
                        operation = rng.randrange(3)
                        if operation == 0:
                            slot = pointer
                            ip_address = rng.choice(addresses)
                            mac_address = 0x020000000000 + rng.randrange(1 << 40)
                            yield from update_entry(dut, ip_address, mac_address)
                            model[slot].update(
                                valid=True,
                                ip=ip_address,
                                mac=mac_address,
                                generation=model[slot]["generation"] + 1,
                            )
                            pointer = (pointer + 1) % entries
                        elif operation == 1:
                            slot = rng.randrange(entries)
                            yield from invalidate_entry(dut, slot)
                            model[slot]["valid"] = False
                            model[slot]["generation"] += 1
                        else:
                            ip_address = rng.choice(addresses + [0xFFFFFFFF])
                            lookup_count += 1
                            yield from lookup_entry(dut, ip_address, results)
                            matches = [
                                index for index, entry in enumerate(model)
                                if entry["valid"] and entry["ip"] == ip_address
                            ]
                            if matches:
                                slot = matches[0]
                                expected = (
                                    0, model[slot]["mac"], slot,
                                    model[slot]["generation"],
                                )
                            else:
                                expected = (1, 0, 0, 0)
                            self.assertEqual(
                                results[-1], expected,
                                msg=(entries, step, ip_address, results[-1], expected, model),
                            )

                run_simulation(dut, generator())
                self.assertEqual(len(results), lookup_count)


    def test_table_hit_survives_other_endpoint_timeout_and_revocation(self):
        table = LiteEthARPTable(clk_freq=100, entries=1, max_requests=1)
        table_results = []
        arp_requests = []

        @passive
        def arp_monitor():
            while True:
                yield
                source_valid = yield table.source.valid
                source_ready = yield table.source.ready
                source_request = yield table.source.request
                if source_valid and source_ready and source_request:
                    arp_requests.append((yield table.source.ip_address))

        def generator():
            yield table.response.ready.eq(1)
            yield table.source.ready.eq(1)
            yield table.cache.clear_enable.eq(0)
            for _ in range(8):
                yield

            # First lookup misses and emits one ARP request; answer it through the RX path.
            yield table.request.valid.eq(1)
            yield table.request.ip_address.eq(IP_A)
            yield
            for _ in range(128):
                if (yield table.request.ready):
                    break
                yield
            else:
                raise AssertionError("GOOD table request was not accepted")
            yield table.request.valid.eq(0)

            for _ in range(128):
                source_valid = yield table.source.valid
                source_request = yield table.source.request
                if source_valid and source_request:
                    break
                yield
            else:
                raise AssertionError("GOOD ARP request was not emitted")

            yield table.sink.valid.eq(1)
            yield table.sink.reply.eq(1)
            yield table.sink.request.eq(0)
            yield table.sink.ip_address.eq(IP_A)
            yield table.sink.mac_address.eq(MAC_A)
            for _ in range(300):
                if (yield table.response.valid):
                    table_results.append((
                        (yield table.response.failed),
                        (yield table.response.mac_address),
                    ))
                    break
                yield
            else:
                raise AssertionError("GOOD ARP reply did not complete lookup")
            yield table.sink.valid.eq(0)
            yield table.sink.reply.eq(0)
            yield
            self.assertEqual(table_results[-1], (0, MAC_A))
            self.assertEqual(arp_requests, [IP_A])
            self.assertEqual((yield table.cache.entry_valid), 0b01)

            yield from table_lookup(table, IP_B, table_results)
            self.assertEqual(table_results[-1][0], 1)
            self.assertEqual(arp_requests, [IP_A, IP_B])
            self.assertEqual((yield table.cache.entry_valid), 0b01)

            yield from table_lookup(table, IP_A, table_results)
            self.assertEqual(table_results[-1], (0, MAC_A))
            self.assertEqual(arp_requests, [IP_A, IP_B])

            yield from invalidate_entry(table, 0)
            self.assertEqual((yield table.cache.entry_valid), 0)
            yield from table_lookup(table, IP_A, table_results)
            self.assertEqual(table_results[-1][0], 1)
            self.assertEqual(arp_requests, [IP_A, IP_B, IP_A])

        run_simulation(table, [generator(), arp_monitor()])


@unittest.skipUnless(icarus_available(), "Working Icarus Verilog required")
class TestARPCacheHardeningRTL(unittest.TestCase):
    def test_same_cycle_maintenance_and_readback(self):
        dut = LiteEthARPCache(entries=2, clk_freq=100e6)
        run_iverilog(dut, {
            "enable": dut.enable,
            "clear_enable": dut.clear_enable,
            "update_valid": dut.update.valid,
            "update_ip": dut.update.ip_address,
            "update_mac": dut.update.mac_address,
            "request_valid": dut.request.valid,
            "request_ip": dut.request.ip_address,
            "invalidate_valid": dut.invalidate.valid,
            "invalidate_entry": dut.invalidate.entry,
        }, {
            "update_ready": dut.update.ready,
            "request_ready": dut.request.ready,
            "invalidate_ready": dut.invalidate.ready,
            "response_valid": dut.response.valid,
            "response_error": dut.response.error,
            "response_mac": dut.response.mac_address,
            "response_entry": dut.response_entry,
            "response_identity": dut.response_identity,
            "entry_valid": dut.entry_valid,
            "entry_ip": dut.entry_ip_addresses,
            "entry_mac": dut.entry_mac_addresses,
        }, '''
task automatic update_entry(input [31:0] ip, input [47:0] mac);
    begin
        @(negedge sys_clk);
        update_valid = 1;
        update_ip = ip;
        update_mac = mac;
        @(posedge sys_clk);
        while (!update_ready) @(posedge sys_clk);
        @(negedge sys_clk);
        update_valid = 0;
        @(negedge sys_clk);
    end
endtask

task automatic invalidate_entry(input [0:0] entry);
    begin
        @(negedge sys_clk);
        invalidate_valid = 1;
        invalidate_entry = entry;
        @(posedge sys_clk);
        while (!invalidate_ready) @(posedge sys_clk);
        @(negedge sys_clk);
        invalidate_valid = 0;
        @(negedge sys_clk);
    end
endtask

task automatic read_ip(input [31:0] ip);
    begin
        @(negedge sys_clk);
        request_valid = 1;
        request_ip = ip;
        @(posedge sys_clk);
        @(negedge sys_clk);
        request_valid = 0;
    end
endtask


initial begin
    repeat (4) @(negedge sys_clk);
    sys_rst = 0;
    enable = 1;
    clear_enable = 0;
    update_valid = 0;
    request_valid = 0;
    invalidate_valid = 0;
    repeat (2) @(negedge sys_clk);

    update_entry(32'h0a000001, 48'h020000000001);
    update_entry(32'h0a000002, 48'h020000000002);
    @(negedge sys_clk);
    if (entry_valid !== 2'b11) $fatal(1, "Both entries should be valid");

    invalidate_entry(0);
    @(negedge sys_clk);
    if (entry_valid !== 2'b10) $fatal(1, "Only slot 1 should remain valid");

    // Reuse entry 0 while presenting its new address and lookup in the same beat.
    @(negedge sys_clk);
    update_valid = 1;
    update_ip = 32'h0a000003;
    update_mac = 48'h020000000003;
    request_valid = 1;
    request_ip = 32'h0a000003;
    @(posedge sys_clk);
    @(negedge sys_clk);
    update_valid = 0;
    request_valid = 0;
    if (!response_valid || response_error !== 1'b0 ||
        response_mac !== 48'h020000000003 || response_entry !== 1'b0 ||
        response_identity !== 8'd3)
        $fatal(1, "Same-beat reuse/read returned wrong identity");
    if (entry_valid !== 2'b11 ||
        entry_ip[31:0] !== 32'h0a000003 ||
        entry_mac[47:0] !== 48'h020000000003)
        $fatal(1, "Reused slot readback is stale");

    // Revoke slot 0 and read it in the same beat: no old hit.
    @(negedge sys_clk);
    invalidate_valid = 1;
    invalidate_entry = 1'b0;
    request_valid = 1;
    request_ip = 32'h0a000003;
    @(posedge sys_clk);
    @(negedge sys_clk);
    invalidate_valid = 0;
    request_valid = 0;
    if (!response_valid || response_error !== 1'b1 ||
        response_mac !== 48'h0 || response_entry !== 1'b0 ||
        response_identity !== 8'd0)
        $fatal(1, "Revoked same-beat read produced an old correspondence");
    if (entry_valid !== 2'b10) $fatal(1, "Revoked slot remained valid");

    read_ip(32'h0a000002);
    if (!response_valid || response_error !== 1'b0 ||
        response_mac !== 48'h020000000002 || response_entry !== 1'b1 ||
        response_identity !== 8'd1)
        $fatal(1, "Surviving entry was not returned");
    $finish;
end
''', cycles=2000)
