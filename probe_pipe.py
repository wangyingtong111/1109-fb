import subprocess, sys, time, os
code = r'''
import sys, time
out = sys.stdout.buffer
err = sys.stderr.buffer
out.write(b"=thread-group-added,id=\"i1\"\n")
out.flush()
time.sleep(0.15)
out.write(b"^exit\n")
out.flush()
out.close()
time.sleep(0.35)
err.write(b"&\"late log\\n\"\n")
err.flush()
err.close()
time.sleep(2.0)
'''
p = subprocess.Popen([sys.executable, '-c', code], stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.PIPE, bufsize=0)
import ctypes
from ctypes import POINTER, WinError, byref, windll, wintypes
from ctypes.wintypes import BOOL, DWORD, HANDLE
import msvcrt
LPDWORD = POINTER(DWORD); PIPE_NOWAIT = wintypes.DWORD(1)
SetNamedPipeHandleState = windll.kernel32.SetNamedPipeHandleState
SetNamedPipeHandleState.argtypes = [HANDLE, LPDWORD, LPDWORD, LPDWORD]
SetNamedPipeHandleState.restype = BOOL
for f in (p.stdout,p.stderr):
    h = msvcrt.get_osfhandle(f.fileno())
    res = SetNamedPipeHandleState(h, byref(PIPE_NOWAIT), None, None)
    print('set nonblock', f is p.stdout, res)
start=time.monotonic()
for i in range(100):
    for name,f in (('out',p.stdout),('err',p.stderr)):
        try:
            r=f.flush()
        except Exception as e:
            print('flush err',name,type(e).__name__,e)
        try:
            b=f.readline()
            print(f'{time.monotonic()-start:.3f}', name, 'poll', p.poll(), 'len', len(b), repr(b[:80]))
        except Exception as e:
            print(f'{time.monotonic()-start:.3f}', name, 'EXC', type(e).__name__, e)
    time.sleep(0.05)
    if time.monotonic()-start>1.2:
        break
p.terminate(); p.wait()
