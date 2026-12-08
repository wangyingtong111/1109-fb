import sys, time, textwrap
from pygdbmi.gdbcontroller import GdbController


def run(mode, timeout=1.0, pre_read=False):
    code = textwrap.dedent(r'''
        import sys, time
        mode = sys.argv[1]
        out = sys.stdout.buffer
        err = sys.stderr.buffer
        if mode == "full":
            out.write(b'=thread-group-added,id="i1"\n'); out.flush()
            time.sleep(0.08)
            out.write(b'*stopped,reason="prompt",thread-id="2",stopped-threads=["2"]\n'); out.flush()
            time.sleep(0.08)
            out.write(b'^done,value="0x42"\n'); out.flush()
            out.close()
            time.sleep(0.15)
            err.write(b'&"final diagnostic from stderr\\n"\n'); err.flush()
            err.close()
        elif mode == "fragment":
            out.write(b'^done,value="0x11"\n'); out.flush(); out.close()
            err.write(b'&"unterminated fragment'); err.flush(); err.close()
        elif mode == "timeout":
            out.write(b'=thread-group-added,id="i1"\n'); out.flush()
            err.write(b'&"waiting without exiting\\n"\n'); err.flush()
            time.sleep(2.0)
    ''')
    g = GdbController(command=[sys.executable, '-c', code, mode])
    if pre_read:
        first = g.get_gdb_response(timeout_sec=0)
        print('pre', [(r['type'], r.get('message'), r.get('stream')) for r in first])
    result = g.exit(timeout_sec=timeout)
    print('\nMODE', mode)
    print('status', result['status'], 'timed_out', result['timed_out'], 'complete', result['complete'], 'rc', result['returncode'])
    print('responses', [(r['type'], r.get('message'), r.get('stream'), r.get('payload')) for r in result['responses']])
    print('incomplete', result['incomplete'])
    print('last_stop_thread', result['last_stop_thread'], 'last_stop', result['last_stop'])
    print('final_query', result['final_query'])
    print('pending', result['pending_requests'])
    print('stdout', len(result['stdout']), 'stderr', len(result['stderr']), 'diag', len(result['diagnostics']))
    print('process?', g.gdb_process)

run('full')
run('fragment')
run('timeout', timeout=0.05)
run('full', pre_read=True)

