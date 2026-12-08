from pygdbmi.gdbcontroller import GdbController
g=GdbController()
g.exit()
try:
    g.write('-file-exec-and-symbols foo')
except Exception as e:
    print(type(e).__name__, repr(e))
else:
    print('no exception')
