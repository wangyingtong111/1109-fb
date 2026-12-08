import sys, time, textwrap
from pygdbmi.gdbcontroller import GdbController
code=textwrap.dedent(r'''
import sys
out=sys.stdout.buffer
out.write(b'=thread-group-added,id="i1"\n'); out.flush(); out.close()
''')
t0=time.monotonic(); g=GdbController(command=[sys.executable,'-c',code]); print('spawn',time.monotonic()-t0)
time.sleep(0.2); print('poll before', g.gdb_process.poll())
r=g.exit(timeout_sec=0.5)
print('elapsed exit',time.monotonic()-t0, 'status',r['status'],'timed',r['timed_out'],'complete',r['complete'],'streams',r['streams'], 'reason',r['reason'])
