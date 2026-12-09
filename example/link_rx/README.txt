Guarded SECDED teaching link receiver
=====================================

This directory contains a MyHDL implementation of the receiver side of a
small teaching transceive link.  Headers have a fixed length: an 8-bit
payload sample protected by a 13-bit SECDED codeword.

Files
-----
ecc.py
    Hamming(12,8) + overall parity codec.  Holds both a pure-Python
    reference model (encode_hamming / decode_hamming) used by the tests and
    convertible MyHDL combinational blocks (ecc_encoder / ecc_decoder).
link_receiver.py
    The receiver: boundary state machine, fixed-capacity input FIFO,
    independent repair/drop evidence registers and a hold-mode output port.
convert_link_receiver.py
    Generates Verilog and VHDL for every block into ./build.
test_link_receiver.py
    Behavioural test bench covering every requirement below.

Codeword layout
---------------
The 12 Hamming-protected bits use the standard numbering: powers of two
are check bits (word indices 0, 1, 3, 7) and the remaining eight positions
(word indices 2, 4, 5, 6, 8, 9, 10, 11) carry the payload.  A 13th bit
(word index 12) is the even-overall parity bit.  SECDED then gives:

* syndrome 0 + even parity  -> clean header,
* syndrome != 0 + odd parity -> single bit located and corrected,
* syndrome 0 + odd parity    -> only the overall parity bit is wrong,
* any other combination      -> double error, uncorrectable.

A single error on a check/parity bit reports STATUS_CHECK_FIX while a
single error on a payload bit reports STATUS_CORRECTED, so corrupting the
check byte can never disguise a bad payload as a recovered sample.

Receiver safety rules
---------------------
The link boundary is either CONFIRMED or DISTURBED.

* A clean header is accepted as RX_FRESH in every state and re-confirms a
  disturbed boundary.
* A single error is delivered as RX_REPAIRED / RX_CHECK_REPAIR only while
  the boundary is CONFIRMED.  Any anomaly, including a successful repair,
  moves the link to DISTURBED until the next clean header.
* In DISTURBED, a header that merely looks repairable is reported as
  RX_PENDING (never trusted as a correction), and a genuine double error is
  reported as RX_DROPPED.  Two consecutive anomalous headers that share the
  same syndrome class therefore cannot both be accepted as repairs.
* The held output (codeword, payload, source tag and status) only changes
  after tx_ready acknowledges the previous publication.  New samples go into
  a 4-deep FIFO and cannot rewrite a published conclusion.
* repair_position/repair_valid and dropped_position/dropped_valid are
  independent fixed-capacity registers, so a real repair and an
  indeterminate result are observable at the same time.

Running
-------
From the repository root, with the project virtualenv active::

    python -m pytest example/link_rx -q -p no:cacheprovider
    python example/link_rx/convert_link_receiver.py

(The cache provider is disabled because the sandboxed workspace may not be
writable for pytest's cache directory.)
