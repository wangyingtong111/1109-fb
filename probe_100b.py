import sys, time, textwrap, collections
from pygdbmi.gdbcontroller import GdbController
code=textwrap.dedent(r'''
import sys
out=sys.stdout.buffer
out.write(b'=thread-group-added,id="i1"\n'); out.flush(); out.close()
''')
t0=time.perf_counter(); counts=collections.Counter(); worst=0
for i in range(100):
    g=GdbController(command=[sys.executable,'-c',code])
    s=time.perf_counter(); r=g.exit(timeout_sec=0.5); d=time.perf_counter()-s
    worst=max(worst,d); counts[r['status']]+=1
    if r['status']!='exited':
        print('bad',i,r['status'],r['timed_out'],r['complete'],r['streams'],r['returncode'])
        break
print('counts',counts,'elapsed',time.perf_counter()-t0,'worst',worst)
