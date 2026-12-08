from pathlib import Path
from amaranth.lib.alu import SaturatingALU, AluOp
from tests.alu_verification import run_python, expected_outputs, convert_verilog, run_iverilog

reqs = [
    (int(AluOp.ADD), 127, 1, 1, 1),
    (int(AluOp.ADD), -128, -1, 2, 1),
    (int(AluOp.SUB), 127, -1, 3, 1),
    (int(AluOp.SUB), -128, 1, 4, 1),
    (int(AluOp.ADD), 126, 1, 5, 1),
    (int(AluOp.ADD), -128, 0, 6, 1),
    (int(AluOp.AND), -1, 1, 7, 1),
    (int(AluOp.ADD), 127, 1, 8, 0),
]
dut = SaturatingALU(8, tag_width=4)
rows, accepted, trace = run_python(dut, reqs, ready_pattern=[1,0,0,1,1,0,1,1,1,1,1,1])
print('accepted', accepted)
print('expected', expected_outputs(8, reqs))
v = convert_verilog(SaturatingALU(8, tag_width=4), 'saturating_alu')
acc2, cycles = run_iverilog(v, rows, 8, 4, Path('build/tmp_iv'), 'saturating_alu')
print('verilog', acc2)
print('cycles', cycles)
print(open('build/tmp_iv/accepted.txt').read()[:400])
assert accepted == expected_outputs(8, reqs)
assert acc2 == accepted
print('OK')
