# Transport layer and test patterns {#transport}

This chapter describes the transport layer, the part of the core that maps converter samples
onto lane octets and back, and the test pattern blocks attached to it. Read it to size the
converter interface of a core and to check a link with a test pattern. The mapping rules of the
standard are explained in [JESD204 in a nutshell](#jesd204-primer).

## At a glance {#tr-glance}

| Item | Value |
|-----------------------|----------------------------------------------------------------|
| Classes | `LiteJESD204BTransportTX`, `LiteJESD204BTransportRX`, `LiteJESD204BControlSampleRX` |
| Test pattern classes | `LiteJESD204BSTPLGenerator`, `LiteJESD204BSTPLChecker` |
| Standards | JESD204B and JESD204C: the same classes |
| User side | One field per converter, `converter0` to `converter<M-1>` |
| Lane side | One field per lane, `lane0` to `lane<L-1>` |
| Lane width | 32 bits (JESD204B), 64 bits (JESD204C) |
| Base transport logic | Combinational: wiring only, no latency |
| Optional report stage | One registered cycle, per-converter valid/ack holding slots |
| Clock domain | `jesd` |
| Supported tail | Per-sample CS fields when `CS <= N' - N`; legacy `CS=0` tail padding |
| Not supported | CF control words, HD format |

## Converter and lane records {#tr-records}

The user side of a core is a record with one field per converter. Each field carries the samples
of that converter for one link clock, packed side by side: sample 0 in the low N bits, the next
sample above it.

The width of a field is `converter_data_width`, a parameter of the core; the number of samples
per link clock is that width divided by N.

The lane side has one field per lane, whose width follows from the converter side: samples per
clock x N' x M / L. The link layer takes 32-bit lanes in JESD204B and 64-bit lanes in JESD204C,
so `converter_data_width` must give exactly that width.

| Link | Lane width | `converter_data_width` |
|----------|------------|--------------------------------|
| JESD204B | 32 bits | 32 x L x N / (M x N') |
| JESD204C | 64 bits | 64 x L x N / (M x N') |

The transport layers assert that `converter_data_width` is a non-zero multiple of N, and the four
cores assert the lane width. The message of a failed lane assertion gives the lane width the
value builds and the `converter_data_width` that fits, with L, M, N and N'.

## Mapping {#tr-mapping}

The transport layer builds each frame in the order of the standard. It takes the S samples of
converter 0, then those of converter 1, up to converter M-1. Each sample is cut into nibbles,
most significant first, and pairs of nibbles make octets.

Lane 0 receives the first F octets of the frame, lane 1 the next F, and so on up to lane L-1.
The figure below shows one link clock of a link with L = 2, M = 4, N = N' = 16 and S = 1, so
F = 4. Each converter gives one 16-bit sample per clock (`converter_data_width` = 16) and each
lane carries one frame of 4 octets.

![Transport mapping for L = 2, M = 4, N' = 16, S = 1. Follow converter 0: its sample splits into
a high and a low octet, which fill the first two octets of lane 0; converter 1 fills the next
two, and converters 2 and 3 fill lane 1.](tr_mapping.svg)

Octet 0 of a lane word, in bits 7 to 0, is the first octet on the line. The sample of converter
0 therefore goes out high octet first, as the standard requires.

When the lane word holds several frames, the transport layer repeats the mapping for each frame,
the first frame in the low octets. With L = 4, M = 4, N' = 16, S = 1 and F = 2, each converter
gives two samples per clock (`converter_data_width` = 32): lane 0 carries sample 0 of converter 0
in octets 0 and 1, then sample 1 in octets 2 and 3.

The RX transport layer applies the same mapping in reverse. Both directions are combinational
and add no latency.

## Control bits and tail bits {#tr-tail-bits}

Each N'-bit word is ordered from MSB to LSB as the N conversion bits, the `CS` control bits and
the remaining tail padding:

```text
[ N conversion bits ][ CS control bits ][ tail padding ]
```

The base TX and RX layers preserve this order. When `CS` is non-zero and fits in the `N' - N`
tail, the TX record `control.converter<i>` carries the control fields packed in the same sample
order as `source.converter<i>`: sample `j` uses bits `j*CS` through `(j+1)*CS-1`. The RX record
`control.converter<i>` presents the decoded fields with the same packing. The scalar
`control_present` (and the alias `control_valid` on the base transport) is constant `1` for a
real CS field.

With `N = 14`, `N' = 16` and `CS = 2`, for example, a sample occupies word bits 15 to 2 and its
two control bits occupy word bits 1 to 0. Control value `0` is still a real control state:
`control.converter<i>` reads zero while `control_present` remains one. With the legacy
`CS = 0` configuration, no `control` record is created and `control_present` is zero; the low
`N' - N` bits are tail padding, the TX still places the N sample at the top and sends the padding
as zero, and the RX returns the same N-bit sample as before. Existing `CS = 0` designs therefore
keep their data mapping. Configurations that advertise more CS bits than fit in `N' - N` keep the
historical sample-only mapping rather than overlapping the sample and control fields.

The JESD204B/C cores expose the same `control` and `control_present` signals on their RX cores
when a physical CS field is present. A TX core adds a user `control` record; in STPL mode its
control input is tied to zero because the STPL generator carries samples only. CF control words
grouped at frame ends and the HD sample-straddling format are still not implemented.

### Paired reports and independent acknowledgement {#tr-control-report}

`LiteJESD204BControlSampleRX` wraps the combinational RX decoder in an optional one-cycle
holding stage. Its `source` and `control` records are the paired, registered reports for one link
clock, with one field per converter and the same packed sample order as the base transport.

For every converter it provides independent `valid`, `ready`, `ack` and `control_valid` state.
A report stays in its converter slot until that converter's `ack` is asserted; a later beat cannot
overwrite an unacknowledged report. Asserting `ack` for one converter changes only that
converter's slot and never clears another converter's established report. When `ack` and
`input_valid` are high every cycle, a new beat is accepted on every link clock with the same
number of samples per beat and one registered cycle of steady-state latency.

The `previous_control` and `previous_control_valid` records hold the control value and presence
of the report immediately before the current held report. Thus, when the next sample is reported,
an observer can still tell whether the preceding value came from a legacy `CS = 0` stream
(`previous_control_valid = 0`) or from a real CS field whose value happened to be zero
(`previous_control_valid = 1`, `previous_control = 0`). The module has a synchronous active-high
`reset` that clears all report and history valid state.

The Python model in `test/model/transport.py` has matching optional `word_bits`,
`control_bits`, `controls` and `return_controls` arguments, and
`test/test_tail_control_contract.py` checks bit order, converter attribution, legacy
compatibility, zero control presence, independent acknowledgement, history and continuous
throughput for 28- and 56-bit converter records.

A design written for an earlier version of the core, which placed the sample in the low N bits of
the word, may shift the samples in its own logic when N is smaller than N'. Remove that shift.

## Test patterns {#tr-stpl}

The test pattern blocks check the transport mapping and the lanes end to end, without real
samples. The generator produces the transport layer test pattern of the core (STPL, "Simple
Transport Layer Pattern" in the code).

The pattern is a fixed value for each sample position of a frame, the same in every frame. The
checker compares what it receives with the same values.

The figure below shows where the blocks sit. In the TX core, `stpl_enable` replaces the user
samples with the generator output. In the RX core, it sends the transport output to the checker
instead of the user side, which then reads zeros.

![Test pattern path. Follow the cyan path: with stpl_enable set, the generator replaces the user
samples at the TX transport input, and the checker takes the RX transport output and counts the
clocks with a mismatch.](tr_stpl.svg)

The value of sample position *j* of converter *i* comes from a seed, the converter index in the
high octet and the sample index in the low octet. With `stpl_random` set (the default), the seed
goes through a multiplication that spreads the bits over 16 bits; otherwise the seed is the
value.

The generator and the checker both cut the value to N bits, so the pattern works for any N with
`stpl_random` set or cleared. Both ends must use the same setting.

```python
def seed_to_data(seed, random=True):
    return ((seed + 1)*0x31415979 + 1) & 0xffff if random else seed
```

The checker increments its 32-bit `errors` counter by one for each link clock in which at least
one sample differs, while its `enable` input is set; its `clear` input sets the counter to 0. The
RX core drives `enable` with `stpl_enable` and `ready`, so the counter only counts while the
pattern is selected and the lanes carry data, and drives `clear` on the rising edge of
`stpl_enable`: each test starts from 0.

To test a link, enable the pattern at both ends, wait for the link to be ready, then read
`stpl_errors`: a link without error reads 0.

The pattern is the formula above, so the checker passes against a TX core of this project or
against a source programmed with the same sample values. The generator has an `errors` signal
that nothing drives.

## In the code {#tr-code}

| Class | File and role |
|--------------------------------------|-----------------------------------------------------|
| `LiteJESD204BTransportTX` | `litejesd204/transport.py`: samples to lane octets |
| `LiteJESD204BTransportRX` | `litejesd204/transport.py`: lane octets to samples |
| `LiteJESD204BControlSampleRX` | `litejesd204/transport.py`: paired control reports with per-converter ack slots |
| `LiteJESD204BSTPLGenerator` | `litejesd204/transport.py`: test pattern generator |
| `LiteJESD204BSTPLChecker` | `litejesd204/transport.py`: test pattern checker, `errors` |

The tests `test/test_transport.py`, `test/test_tail_control_contract.py` and `test/test_model.py` check
the mapping and control reporting against a Python model of the standard
([Simulation and tests](#simulation)).

Where to go next: [JESD204B link layer](#link-204b) for what happens to the lane words,
[TX and RX cores](#cores) for `stpl_enable` and the `stpl_errors` register.
