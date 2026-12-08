import sys, time, textwrap
from pygdbmi.gdbcontroller import GdbController

code = textwrap.dedent(r'''
import sys, time
out=sys.stdout.buffer
out.write(b'=thread-group-added,id="i1"\n'); out.flush()
time.sleep(0.35)
out.write(b'^done,value="late-result"\n'); out.flush()
out.close()
''')
g = GdbController(command=[sys.executable, '-c', code])
time.sleep(0.05)
first = g.get_gdb_response(timeout_sec=0.1)
print('first', [(r['type'], r.get('message'), r.get('payload')) for r in first])
result = g.exit(timeout_sec=1.0)
print('second', [(r['type'], r.get('message'), r.get('payload')) for r in result['responses']])
print('overlap', [r for r in first if r in result['responses']])

code2 = textwrap.dedent(r'''
import sys, time
out=sys.stdout.buffer
err=sys.stderr.buffer
out.write(b'=thread-group-added,id="i1"\n'); out.flush()
time.sleep(2.0)
''')
g2=GdbController(command=[sys.executable,'-c',code2])
g2.write('77-data-evaluate-expression $pc', read_response=False, timeout_sec=0)
res=g2.exit(timeout_sec=0.05)
print('pending', res['pending_requests'], 'count', res['pending_request_count'])
print('all pending', res['all_pending_requests'])
print('status', res['status'])
