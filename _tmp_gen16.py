from amaranth.back import verilog
from amaranth.lib.alu import SaturatingALU
out = verilog.convert(SaturatingALU(16, tag_width=4), name="saturating_alu")
open('_tmp_alu16.v','w').write(out)
