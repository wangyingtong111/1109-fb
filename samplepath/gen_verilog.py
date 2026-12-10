"""Regenerate samplepath/samplepath.v from the Migen source."""

from migen.fhdl import verilog

from .samplepath import SamplePath


def build():
    dut = SamplePath()
    ios = {
        dut.in_valid, dut.in_data, dut.in_tag, dut.pause, dut.flush,
        dut.alarm_event, dut.alarm_ack,
        dut.out_valid, dut.out_data, dut.out_tag, dut.alarm, dut.alarm_count,
        dut.stage1_valid, dut.stage1_data, dut.stage1_tag,
    }
    output = verilog.convert(dut, ios, name="samplepath")
    with open("samplepath/samplepath.v", "w", newline="\n") as f:
        f.write(str(output))


if __name__ == "__main__":
    build()
    print("generated samplepath/samplepath.v")
