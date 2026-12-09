"""Convert the link receiver to Verilog and VHDL.

The generated artifacts are written to a build directory next to this file
to prove that the design is fully convertible (no behavioural-only MyHDL
constructs are used).
"""

import os

from myhdl import Signal, intbv, ResetSignal

from ecc import CODEWORD_BITS, PAYLOAD_BITS, ecc_encoder, ecc_decoder
from link_receiver import link_receiver

SOURCE_BITS = 4


def _receiver_signals():
    return dict(
        clk=Signal(False),
        reset_n=ResetSignal(1, active=0, isasync=True),
        rx_codeword=Signal(intbv(0)[CODEWORD_BITS:]),
        rx_valid=Signal(False),
        rx_source=Signal(intbv(0)[SOURCE_BITS:]),
        tx_codeword=Signal(intbv(0)[CODEWORD_BITS:]),
        tx_payload=Signal(intbv(0)[PAYLOAD_BITS:]),
        tx_source=Signal(intbv(0)[SOURCE_BITS:]),
        tx_status=Signal(intbv(0)[3:]),
        tx_valid=Signal(False),
        tx_ready=Signal(False),
        link_state=Signal(True),
        repair_position=Signal(intbv(0)[4:]),
        repair_valid=Signal(False),
        dropped_position=Signal(intbv(0)[4:]),
        dropped_valid=Signal(False),
        fifo_count=Signal(intbv(0)[3:]),
    )


def _codec_signals():
    return (
        Signal(intbv(0)[PAYLOAD_BITS:]),
        Signal(intbv(0)[CODEWORD_BITS:]),
        Signal(intbv(0)[2:]),
        Signal(intbv(0)[PAYLOAD_BITS:]),
        Signal(intbv(0)[4:]),
    )


def main():
    build_dir = os.path.join(os.path.dirname(__file__), "build")
    os.makedirs(build_dir, exist_ok=True)
    original = os.getcwd()
    os.chdir(build_dir)
    try:
        payload, codeword, status, decoded_payload, position = _codec_signals()
        ecc_encoder(payload, codeword).convert(hdl="Verilog")
        ecc_encoder(payload, codeword).convert(hdl="VHDL")
        ecc_decoder(
            codeword, status, decoded_payload, position
        ).convert(hdl="Verilog")
        ecc_decoder(
            codeword, status, decoded_payload, position
        ).convert(hdl="VHDL")
        link_receiver(**_receiver_signals()).convert(hdl="Verilog")
        link_receiver(**_receiver_signals()).convert(hdl="VHDL")
    finally:
        os.chdir(original)
    print("conversion artifacts written to", build_dir)


if __name__ == "__main__":
    main()
