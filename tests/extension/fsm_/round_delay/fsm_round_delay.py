from __future__ import absolute_import
from __future__ import print_function
import sys
import os

# the next line can be removed after installation
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))))

from veriloggen import *


def mkLed():
    m = Module('blinkled')
    clk = m.Input('CLK')
    rst = m.Input('RST')

    start = m.Input('start')
    cancel = m.Input('cancel')
    data = m.Input('data', 8)
    value = m.OutputReg('value', 8, initval=0)

    fsm = FSM(m, 'fsm', clk, rst)

    # An independent cancel signal can revoke the not-yet-committed action.
    fsm.CancelOn(cancel)

    # Capture the admission value and carry an abort-generation tag through
    # the delay pipeline.
    fsm.If(start).RoundDelay(3)(
        value(data)
    )

    fsm.If(cancel).goto_init()
    fsm.If(start).goto_next()
    fsm.goto_next()
    fsm.goto_next()
    fsm.goto_init()

    fsm.make_always()

    return m


def mkTest():
    m = Module('test')
    clk = m.Reg('CLK')
    rst = m.Reg('RST')
    start = m.Reg('start')
    cancel = m.Reg('cancel')
    data = m.Reg('data', 8)
    value = m.Wire('value', 8)

    uut = m.Instance(mkLed(), 'uut',
                     ports=(('CLK', clk), ('RST', rst),
                            ('start', start), ('cancel', cancel),
                            ('data', data), ('value', value)))

    simulation.setup_clock(m, clk, hperiod=5)
    init = simulation.setup_reset(m, rst, period=100)

    init.add(
        Delay(1000),
        Systask('finish'),
    )

    return m


if __name__ == '__main__':
    test = mkTest()
    verilog = test.to_verilog('tmp.v')
    print(verilog)
