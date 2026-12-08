from amaranth.back import verilog
from amaranth.lib.alu import SaturatingALU
out = verilog.convert(SaturatingALU(8, tag_width=4), name="saturating_alu")
open('_tmp_alu.v','w').write(out)
