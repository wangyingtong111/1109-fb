import sys, textwrap
from pygdbmi.gdbcontroller import GdbController
code=textwrap.dedent(r'''
import sys
out=sys.stdout.buffer
out.write(b'*stopped,reason="breakpoint-hit",thread-id="2",stopped-threads=["2"]\n'); out.flush()
for line in sys.stdin.buffer:
    line=line.strip()
    if line.startswith(b'77-'):
        out.write(b'77^done,value="thread-2-pc"\n'); out.flush()
    elif line.startswith(b'-gdb-exit'):
        out.write(b'^exit\n'); out.flush(); break
out.close()
''')
g=GdbController(command=[sys.executable,'-c',code])
r0=g.get_gdb_response(timeout_sec=0.5)
print('stop',[(x.get('type'),x.get('message'),x.get('payload')) for x in r0])
g.write('77-data-evaluate-expression $pc', read_response=False, timeout_sec=0)
r=g.exit(timeout_sec=1)
print('status',r['status'])
print('last stop thread',r['last_stop_thread'])
print('final query',r['final_query'])
print('responses',[(x.get('type'),x.get('message'),x.get('token'),x.get('stream'),x.get('payload')) for x in r['responses']])
print('pending',r['pending_requests'])



