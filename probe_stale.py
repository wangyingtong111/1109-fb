import sys, textwrap
from pygdbmi.gdbcontroller import GdbController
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
assert r2['responses'][0]['payload']=={'id':'i2'}
assert r2['incomplete']['stdout'] is None
