# The PHY {#phy}

This chapter describes the PHY: the block that turns elements into SCL and SDA activity and
reports what happened on the bus. Read it to choose a speed, to understand the status flags or to
check the bus timing of a design. START, STOP, ACK and clock stretching are explained in
[I2C in a nutshell](#i2c-primer).

## At a glance {#phy-glance}

| Item | Value |
|---------------------|-----------------------------------------------------------------------|
| Classes | `LiteI2CPHYCore` (`litei2c/phy/generic.py`), `LiteI2CClkGen` (`litei2c/clkgen.py`) |
| Input | Elements: address, up to 4 bytes out, up to 4 bytes in, recover bit |
| Output | One status element per element |
| Speed register | `speed_mode`: 0 = 100 kHz, 1 = 400 kHz, 2 = 1 MHz, 3 = 100 kHz (reserved) |
| SCL low and high | Independent counters, at least tLOW and tHIGH; fractional periods keep the average rate |
| Clock stretching | Followed while SCL reads low after its release, 25 ms timeout per stretch |
| Pins | Open drain, through `SDRTristate` or split `_o`/`_oe`/`_i` pads |
| Pull-ups | External, on the board or in the FPGA pin settings |
| Errors | NACK, bus not free, stretch timeout, arbitration lost, bus not released |
| Bus recovery | START, 10 clocks with SDA released, repeated START, STOP |
| Vendor primitives | None: any FPGA family that LiteX supports |

## Clock generator {#phy-clkgen}

The clock generator divides the PHY clock, `sys` unless `clock_domain` names another one, into
SCL periods with separate low and high counters. SCL is low during phases 1 and 2 and released
during phases 3 and 0.

The generator also pulses two strobes: `tx` at the end of phase 1, inside the low time, and `rx`
at the end of phase 3, inside the high time. Phase 3 only counts while SCL reads high
([Clock stretching](#phy-stretch)).

The PHY changes SDA on `tx` and samples it on `rx`, so that SDA is stable while SCL is high, as
I2C requires. The figure below shows one phase of three cycles of the PHY clock.

![Clock generator. Follow the dotted lines: SDA changes on the tx strobe, in the middle of the
low time, and is sampled on the rx strobe, in the middle of the high time.](phy_clkgen.svg)

The nominal SCL period in PHY cycles is `sys_clk_freq / fSCL`, kept as an integer fraction. The
low counter uses `ceil(sys_clk_freq x tLOW)` cycles or the nominal period left by the high
minimum, whichever count is larger. The high counter receives the rest of the period, so each
single pin low and high phase meets its own minimum. If the ratio is not an integer, a fractional
accumulator alternates between the two nearest period lengths; the average period remains
`sys_clk_freq / fSCL`, within one percent.

| PHY clock | Standard-mode | Fast-mode | Fast-mode Plus |
|-----------:|---------------------:|---------------------:|---------------------:|
| 25 MHz | 100.0 kHz | 400.0 kHz | 1.000 MHz |
| 48 MHz | 100.0 kHz | 400.0 kHz | 1.000 MHz |
| 50 MHz | 100.0 kHz | 400.0 kHz | 1.000 MHz |
| 100 MHz | 100.0 kHz | 400.0 kHz | 1.000 MHz |
| 125 MHz | 100.0 kHz | 400.0 kHz | 1.000 MHz |

The hardware records list the earlier, equal-phase implementation at a 50 MHz PHY clock. The
current timing plans keep the selected average frequency while respecting the separate tLOW and
tHIGH minimums ([Hardware records](#boards-records)).

The timing plans are constants computed at build time, and the speed register picks one of them.
Speed code 3 is reserved and selects the 100 kHz plan, the slowest one. The counter is sized
for the longest plan, the Standard-mode one.

The clock generator captures the selected plan when a transfer starts and holds it until the
transfer ends: a speed change between two transfers cannot mix two plans in one SCL period, and
an accepted transfer keeps its original timing. The PHY also applies a new speed only while its
`active` input is 0. Write the speed register before software sets `active` ([The register
master](#master)); a speed written while `active` is 1 takes effect at the next release of the
bus.

## Clock stretching {#phy-stretch}

A target slows the bus down by holding SCL low after the controller releases it. The clock
generator releases SCL at the start of phase 3 and reads it during the whole phase. While SCL
reads low, the counter of phase 3 restarts, so the high phase counters finish after SCL reads
high. The `rx` strobe then fires and the bit is sampled.

The SCL high time is counted from the rise that the PHY reads, after a stretch as after the plain
rise time of the line ([Bus timing](#phy-timing)). The first cycle in which the input still reads
low is the input-register/line delay; it is consumed from the high count, so that delay does not
stretch every SCL period by one clock when no target is stretching.

A stretch lasts at most 25 ms, counted from the release of SCL: `ceil(sys_clk_freq / 40)` cycles
of the PHY clock. After that, the generator goes on as if SCL were high, the PHY completes the
transaction, and the status element reports a bus error.

Each stretch has its own timeout, so a target that stretches every bit is never cut off as long
as each stretch stays under 25 ms.

Stretching detection needs the SCL input: with split pads, the PHY sees SCL high at all times
when `scl_i` is missing, and does not detect stretching.

## Open-drain pins {#phy-io}

I2C lines are open drain: a device pulls a line low or releases it, and a pull-up resistor brings
it high ([I2C in a nutshell](#i2c-primer)). The PHY follows this rule on both lines: it drives the
output enable of the pin with a constant 0 as output, and never drives a high level. The figure
below shows the arrangement.

![Open-drain pins. Look at the pull-up: it is the only source of the high level, so a target that
pulls the line low always wins.](phy_io.svg)

With a pads record holding `scl` and `sda`, the PHY instantiates one `SDRTristate` per line. Its
input is registered, which delays what the PHY sees by a cycle or two of the PHY clock; the PHY
tolerates that delay.

With split pads, the PHY drives the outputs and reads the inputs itself, and an external buffer
or a simulation model builds the line:

- `scl_o`, `scl_oe`: SCL output (always 0) and output enable.
- `sda_o`, `sda_oe`: SDA output and output enable.
- `scl_i`, `sda_i`: the levels read back.

The core configures no pull-up. Put pull-up resistors on the board, sized for the bus capacitance
and the speed, or enable the pull-ups of the FPGA pins in the platform file for short, slow buses.
[Integration](#integ-pads) shows both.

## State machine {#phy-fsm}

The PHY is one state machine of 35 states. The figure below groups them by role; the
table after it maps the groups to the states of the code.

![PHY state machine by group. Follow a write-then-read: START, the address with W, the written
bytes, a repeated START back to START and the address with R, the read bytes, then STOP and the
return of the status element to idle.](phy_fsm.svg)

| Group | States | Role |
|----------------|---------------------------------------------|---------------------------------|
| Idle | `WAIT-DATA` | Wait for `active` and an element, check the bus is free |
| START | `START`, `START-HOLD` | SDA low while SCL is high, then the START hold time |
| Address | `ADDR`, `ADDR-RW`, `ADDR-ACK` | 7 address bits, R/W, target ACK |
| Write | `PRE-TX`, `TX`, `TX-ACK`, `TX-BEFORE-NEXT` | Bytes out, target ACK per byte |
| Write chunk | `TX-PRE-WAIT`, `TX-WAIT-SEND-STATUS`, `TX-WAIT` | Status, SCL held low |
| Repeated START | `REPEATED-START-1`, `REPEATED-START-2`, `REPEATED-START-SETUP` | Release SDA, setup time, then a new START |
| Read | `PRE-RX`, `RX`, `RX-PRE-ACK`, `RX-ACK`, `RX-NACK` | Bytes in, ACK or final NACK |
| Read chunk | `RX-WAIT-SEND-STATUS`, `RX-WAIT` | Status with data, SCL held low |
| STOP | `STOP-PRE`, `STOP`, `STOP-SETUP`, `XFER-END-SETTLE`, `XFER-END-WAIT-BUS` | STOP with its setup time, wait for release |
| End | `XFER-END`, `SEND-STATUS-DATA`, `BUS-FREE` | Status element, bus-free time |
| Errors | `NACK-ERROR`, `ARBITRATION-LOST` | NACK seen: go to STOP; arbitration lost: release the bus, no STOP |
| Recovery | `RECOVER-1`, `RECOVER-2` | 10 clocks, repeated START, then STOP |

The PHY accepts the element at the end of the transaction, or at the end of a 4-byte chunk. A
user stream therefore holds the element valid until the PHY has finished with it. The status
element follows at once.

After the STOP, the PHY waits for both lines to read high, for at most one SCL period, or 25 ms
when SCL stays low (the stretch timeout). This absorbs the rise time of the pull-ups and the
registered inputs.

It then returns the status
element and keeps the bus idle for one more SCL period before it accepts the next element.

## Errors {#phy-errors}

The status element has two error flags. `nack` says that the transaction did not complete;
`bus_error` says that the bus itself misbehaved. A bus error always sets `nack` too. The figure
below shows the sources of each flag.

![Error flags. Look at the left column: a target NACK is the only source of nack alone; every
other source is a bus error.](phy_errors.svg)

| Condition | Detection | Flags | Bus activity |
|----------------------------|--------------------------------------|---------------------|------------------|
| Target NACK | SDA high at the ACK of the address or a written byte | `nack` | STOP |
| Bus not free | SCL or SDA low when an element arrives | `nack`, `bus_error` | None |
| Stretch timeout | SCL low for 25 ms from the middle of the high time | `nack`, `bus_error` | Transaction completes |
| Arbitration lost | SDA low while the PHY sends a 1 | `nack`, `bus_error` | Bus released, no STOP |
| Bus not released | SCL or SDA low after the STOP | `nack`, `bus_error` | None |

A NACK on the address is the normal answer of an absent device: an address probe uses it.
Software tests `bus_error` first, then `nack`, to tell a stuck or noisy bus from a missing
device.

Arbitration loss is checked during the address, the written bytes, the repeated START and the
final NACK of a read. When it is detected, the PHY releases SDA and SCL at once and sends no
STOP, as a controller that loses arbitration must ([I2C in a nutshell](#i2c-primer)). It then
returns the status element.

Software retries the element later: while the other controller owns the bus, a new element ends
with a "bus not free" error. A bus with several controllers has no hardware record
([What it is not](#intro-limits)).

## Bus recovery {#phy-recovery}

A target reset in the middle of a read may hold SDA low, waiting for clocks that never come. The
bus is then stuck: every element ends with a "bus not free" error. An element with the `recover`
bit set skips the bus-free check and runs the recovery sequence instead of a transaction.

The PHY drives a START, then ten clock pulses with SDA released, a repeated START and a STOP.
The pulses let a target finish the byte it was sending and see a NACK; UM10204 asks for nine, and
one more is harmless. The status element then reports whether the bus is free: `nack` at 0 means
the recovery worked.

Recovery cannot clear a bus where a target holds SCL low: each pulse then waits for the 25 ms
stretch timeout, and the status reports a bus error.

## Bus timing {#phy-timing}

The low phase is `tLOW` cycles, the high phase is the rest of the nominal period and at least
`tHIGH` cycles. The condition setup/hold phases keep SCL high or low for the corresponding part
of a period around the SDA edge. The code gives the values below, computed for a 100 MHz PHY
clock and checked in simulation (`test/test_timing.py`).

| Timing (UM10204 name) | Value | Standard-mode | Fast-mode | Fast-mode Plus |
|------------------------|--------------------|---------------------:|-----------------:|-----------------:|
| SCL low, tLOW | at least tLOW | 4.7 µs | 1.3 µs | 500 ns |
| SCL high, tHIGH | rest of the period, at least tHIGH | 5.3 µs | 1.2 µs | 500 ns |
| START hold, tHD;STA | phase around SDA edge | 7.65 µs | 1.85 µs | 750 ns |
| Repeated START setup, tSU;STA | phase around SDA edge | 7.65 µs | 1.85 µs | 750 ns |
| STOP setup, tSU;STO | phase around SDA edge | 7.64 µs | 1.84 µs | 740 ns |
| Data setup, tSU;DAT | first low segment | 2.35 µs | 650 ns | 250 ns |
| Bus free, tBUF | at least one period | 10.07 µs | 2.57 µs | 1.07 µs |

Every value meets the minimum of the I2C-bus specification for its mode (NXP UM10204,
characteristics of the SDA and SCL bus lines; [Speeds and timing](#primer-timing)). The low and
high counters are rounded up independently, and their fractional periods alternate between two
integer lengths, so this holds for non-integer PHY clock ratios too.

Around a START, a repeated START and a STOP, the PHY keeps SCL released for the configured high
parts next to the SDA edge. The setup times count from the SCL rise that the PHY reads, as the
high time does, so a clock stretch or a slow rise does not shorten them.

The first START of a transaction holds longer: SDA falls as the PHY leaves idle, and SCL falls
one high tail plus a full SCL period later. The SCL rise that the PHY reads comes later than the
rise on the line, by the input register and the threshold of the pin. The clock generator
consumes one delayed cycle from the high count, so that delay does not add to every period;
target-driven stretching remains additive.

The [Hardware records](#boards-records) give the timings measured on a board in Standard-mode
and Fast-mode. When a target misbehaves at one speed, try the next lower speed mode
([Debugging](#debugging)).

## In the code {#phy-code}

| Class or function | File and role |
|--------------------|-----------------------------------------------------------------------|
| `LiteI2CPHYCore` | `litei2c/phy/generic.py`: speed register, SDA pin, state machine, errors |
| `LiteI2CClkGen` | `litei2c/clkgen.py`: low/high phases, fractional periods, strobes, stretching, SCL pin |
| `_period_config` | `litei2c/clkgen.py`: low/high minimums and period dither of a speed mode |
| `freq_to_div` | `litei2c/clkgen.py`: coarse quarter divisor kept for `div` |
| `ResyncReg` | `litei2c/common.py`: brings the speed register into the PHY domain |

Next: [The register master](#master) to drive the PHY from software.
