# AHB-Lite to Wishbone bridge (`ahb_to_wb`)

A small, fully verified protocol bridge for a small SoC.  It attaches a
pipelined **AHB-Lite (AMBA 3)** master to a single-word **classic
Wishbone (B4)** slave.

## The timing problem

An AHB master presents the *next* transfer's address phase one cycle
before the current transfer's data phase (and the underlying Wishbone
handshake) has finished.  While `HREADY` is low the master keeps driving
the address-side signals, but only the signals on an **accepted address
phase** may be sampled.  Everything the master presents while the bridge
is busy that is not the single accepted next request must be ignored, so
no transfer is ever resubmitted.

## Design: bounded in-flight storage

The bridge (`rtl/ahb_to_wb.v`) keeps exactly two slots plus a response
register — there is no unbounded queue:

| Element | Purpose |
| --- | --- |
| **active slot** (`act_*`) | the request currently translated to Wishbone |
| **pending slot** (`pend_*`, one deep) | the single request whose address phase was accepted while the active transfer is running |
| **response register** (`rsp_rdata`) | captured read data / error held across the two AHB phases |

The FSM has five states:

1. `ST_IDLE` – bus ready (`HREADY=1`); accepts the first request.
2. `ST_SETUP` – one wait cycle; captures write data for a fresh request.
3. `ST_ACTIVE` – runs the Wishbone transaction until `ACK`/`ERR`; a
   pipelined next request is latched into the pending slot here, and on
   completion the pending request is promoted.
4. `ST_ERROR` / `ST_ERROR2` – the mandatory two-cycle AHB error response
   (`HREADY=0,HRESP=1` then `HREADY=1,HRESP=1`).

### Correct write-data pairing

On the edge a pending *address* is accepted, `HWDATA` still belongs to the
active transfer.  A two-stage timer (`pend_cap_d`/`pend_cap_d2`) captures
the pending write's own payload on the following edges when the master
drives that transfer's data phase, so address and data are always paired
correctly regardless of pipeline depth.  A promoted pending request
carries its own data (`from_pending`) and is not overwritten in `SETUP`.

### No extra wait for aligned transfers

`HREADY` in `ST_ACTIVE` is driven combinationally from the Wishbone
handshake (`wb_ack || wb_err`).  A classic slave that answers immediately
therefore adds no wait beyond the single `SETUP` cycle required by the
crossing; normal aligned transactions are not stalled an extra beat.

All output logic uses fully assigned `always @(*)` blocks (default values
first), so **no latches are inferred** (confirmed by Yosys).

## Directory layout

```
ahb_wb_bridge/
  rtl/ahb_to_wb.v          synthesizable bridge
  tb/wb_small_slave.v      Wishbone slave: waits, errors, scoreboard,
                           byte-enabled memory (records real fabric hits)
  tb/ahb_master_bfm.v      deterministic AHB master + golden model +
                           response FIFO and completion log
  tb/tb_ahb_to_wb.v        main self-checking testbench (6 scenarios)
  tb/tb_pipeline.v         overlapping/pending-slot test
  synth/synth.ys           Yosys synthesis + latch/resource report
  formal/ahb_to_wb.sby     SymbiYosys bounded-model-check config
  formal/ahb_to_wb_formal.v assumptions + bounded-in-flight assertions
  run_sim.ps1, run_synth.ps1, run_formal.ps1
```

## What is verified

The main testbench (`tb_ahb_to_wb.v`) covers:

1. Single no-wait requests with mixed widths (byte / halfword / word) and
   mixed read/write directions.
2. Adjacent transfers of different widths and directions under
   multi-cycle slave waits, including address-side **decoy** toggling
   while `HREADY` is low — the bogus address must never reach the fabric.
3. A slave **error** round followed by a healthy recovery transaction.
4. Back-to-back aligned word throughput (cycles measured).
5. A read immediately followed by a write.
6. An error followed by a new value on the address side; it is accepted
   once and never duplicated.

Every AHB completion is cross-checked entry-for-entry against the
Wishbone slave's fabric acceptance scoreboard (address, byte select,
direction, error flag, write data), and the decoy address
`0xDEAD_BEEF` is asserted never to appear on the fabric.

Formal BMC proves (30 cycles, `smtbmc z3`):

* at most one pending request exists (bounded in-flight storage);
* accepted requests can never outrun completed fabric transactions by
  more than the active + pending capacity;
* a request is not accepted while the pending slot is full;
* the two-cycle error response protocol;
* every Wishbone strobe has a valid select inside an active cycle.

## Running

Simulation (Icarus Verilog):

```powershell
./run_sim.ps1
# or manually:
iverilog -g2012 -Wall -o work/sim.vvp rtl/ahb_to_wb.v tb/wb_small_slave.v `
  tb/ahb_master_bfm.v tb/tb_ahb_to_wb.v
vvp work/sim.vvp +DUMP        # writes work/ahb_wb.vcd
```

Synthesis (latch check + gate netlist):

```powershell
./run_synth.ps1
```

Formal verification:

```powershell
./run_formal.ps1
```
