# Wishbone write-back cache error verification

This directory checks the error path of
`litex/soc/interconnect/wishbone.py::Cache` at the Verilog level. A
self-checking testbench drives the failed transaction directly; software only
generates the DUT and starts the simulator.

The testbench checks:

1. A dirty line is evicted. Beat 0 ACKs and beat 1 returns `ERR`.
2. The accepted word reaches external memory, while the undelivered word stays
   protected in the cache.
3. A clean unrelated line still reads normally and causes no writeback.
4. Re-accessing the failed line hits from the protected copy with the original
   read-hit latency and no bus traffic.
5. A second byte group written after recovery is merged with the older
   undelivered modification.
6. Retrying the conflict writes the complete original line using the normal
   writeback byte mask, then refills the replacement line.
7. A very late acknowledgement is waited for rather than treated as a timeout.
8. A refill that errors midway is never installed as a hit.

Run everything with:

```sh
./run.ps1     # Windows
./run.sh      # Linux/macOS
```

The run regenerates `cache_top.v`, writes `cache_err.vcd`, runs the Icarus
testbench, and synthesises with Yosys. `synth_check.ys` fails if any latch is
inferred.
