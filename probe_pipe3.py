import subprocess, sys, time, os, ctypes
from ctypes import POINTER, byref, windll, wintypes
from ctypes.wintypes import BOOL, DWORD, HANDLE
import msvcrt
code = r'''
import sys, time
out = sys.stdout.buffer; err = sys.stderr.buffer
out.write(b"=thread-group-added,id=\"i1\"\n"); out.flush(); time.sleep(0.15)
out.write(b"^exit\n"); out.flush(); out.close(); time.sleep(0.35)
err.write(b"&\"late log\\n\"\n"); err.flush(); err.close(); time.sleep(2.0)
'''
p = subprocess.Popen([sys.executable, '-c', code], stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.PIPE, bufsize=0)
LPDWORD = POINTER(DWORD); PIPE_NOWAIT = wintypes.DWORD(1)
SetNamedPipeHandleState = windll.kernel32.SetNamedPipeHandleState
SetNamedPipeHandleState.argtypes = [HANDLE, LPDWORD, LPDWORD, LPDWORD]
SetNamedPipeHandleState.restype = BOOL
for f in (p.stdout,p.stderr):
    h = msvcrt.get_osfhandle(f.fileno())
    print('set', f is p.stdout, SetNamedPipeHandleState(h, byref(PIPE_NOWAIT), None, None))
# peek function
PeekNamedPipe = windll.kernel32.PeekNamedPipe
PeekNamedPipe.argtypes=[HANDLE, ctypes.c_void_p, DWORD, POINTER(DWORD), POINTER(DWORD), POINTER(DWORD)]
PeekNamedPipe.restype=BOOL
start=time.monotonic()
for i in range(120):
    for name,f in (('out',p.stdout),('err',p.stderr)):
        h=msvcrt.get_osfhandle(f.fileno()); avail=DWORD(); left=DWORD()
        ok=PeekNamedPipe(h,None,0,byref(avail),byref(left),None)
        # os.read directly
        try:
            b=os.read(f.fileno(), 65536)
            rr=('ok',len(b),b[:40])
        except Exception as e:
            rr=('ERR',getattr(e,'winerror',None),getattr(e,'errno',None),str(e))
        print(f'{time.monotonic()-start:.3f} {name} poll={p.poll()} peek={ok},{getattr(avail,"value",None)} read={rr}')
    time.sleep(0.06)
    if time.monotonic()-start>5.0: break
p.terminate(); p.wait()

