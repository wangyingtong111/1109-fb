import sys, time, textwrap, os
from pygdbmi.gdbcontroller import GdbController
code = textwrap.dedent(r'''
import sys
out=sys.stdout.buffer
out.write(b'=thread-group-added,id="i1"\n'); out.flush()
out.close()
''')
t0=time.perf_counter()
for i in range(100):
    g=GdbController(command=[sys.executable,'-c',code])
    r=g.exit(timeout_sec=0.5)
    assert r['status']=='exited', r['status']
    assert g.gdb_process is None
print('elapsed', time.perf_counter()-t0)
# second controller should not inherit first fragment
code1=textwrap.dedent(r'''
import sys
out=sys.stdout.buffer
out.write(b'^done,value="first-fragment'); out.flush(); out.close()
''')
code2=textwrap.dedent(r'''
import sys
out=sys.stdout.buffer
out.write(b'=thread-group-added,id="i2"\n'); out.flush(); out.close()
''')
g1=GdbController(command=[sys.executable,'-c',code1]); r1=g1.exit(timeout_sec=0.5)
g2=GdbController(command=[sys.executable,'-c',code2]); r2=g2.exit(timeout_sec=0.5)
print('g1 incomplete', r1['incomplete'])
print('g2 responses', r2['responses'])
print('g2 incomplete', r2['incomplete'])
