# AXI-Lite Reorder Slave

A synthesizable AXI4-Lite slave that accepts write-address and write-data
channels independently and reassociates them by actual accepted arrival order.

## Files

- `axi_lite_reorder_slave.v`: parameterized RTL peripheral.
- `tb_axi_lite_reorder_slave.v`: directed cycle-accurate regression covering
  early W data, two outstanding writes, BREADY stalls, byte masks, reads,
  single-channel requests, and reset truncation.
- `tb_axi_lite_reorder_random.v`: deterministic randomized interleaving test
  with a byte-accurate reference memory.
- `tb_axi_lite_reorder_throughput.v`: back-to-back capacity check proving one
  AW, W, and B handshake per cycle in normal traffic.
- `test_axi_lite_reorder_slave.py`: pytest entry point that runs all
  testbenches with Yosys `sim`.

## Contract

- `AW` and `W` handshakes are acknowledged from independent small FIFOs.
- The k-th accepted address and k-th accepted data/mask are paired in arrival
  order.
- A byte store and one `B` response are created only after both halves and
  `WSTRB` are present and response capacity exists.
- `BVALID`/`BRESP` remain stable while `BREADY` is low; each accepted write
  produces exactly one response.
- Synchronous reset clears all queue pointers, occupancy, and pending
  responses, so truncated half transactions cannot enter a later run.
- The read channel has independent AR/R buffering and returns byte-enable
  assembled data from the same memory.

Run the checks with:

```sh
python -m pytest examples/axi_lite_reorder_slave/test_axi_lite_reorder_slave.py -q
```

The directed test records `aw=8 w=8 commit=7 b=7 ar=7 r=7` because two
single-channel half requests are deliberately flushed by reset.  The final
post-reset transaction is the seventh completed write and response.
