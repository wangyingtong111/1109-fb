import codecs
import os
import tempfile


root = os.path.dirname(os.path.abspath(__file__))
tempfile.tempdir = root
def mkdtemp(suffix='', prefix='tmp', dir=None):
    directory = root if dir is None else dir
    name = codecs.encode(os.urandom(8), 'hex').decode('ascii')
    path = os.path.join(directory, '%s%s%s' % (prefix, name, suffix))
    os.makedirs(path, 0o777)
    return path


tempfile.mkdtemp = mkdtemp
