from itertools import count
import tempfile
import os
from collections import OrderedDict
import shutil

from migen.fhdl.namer import build_namespace


def vcd_codes():
    codechars = [chr(i) for i in range(33, 127)]
    for n in count():
        q, r = divmod(n, len(codechars))
        code = codechars[r]
        while q > 0:
            q, r = divmod(q, len(codechars))
            code = codechars[r] + code
        yield code


class VCDWriter:
    def __init__(self, filename, module_name=None, signals=None,
                 hierarchical=True, root_name=None):
        self.filename = filename
        self.module_name = module_name
        self.hierarchical = hierarchical
        self.root_name = root_name
        self.buffer_file = tempfile.TemporaryFile(
            dir=os.path.dirname(filename), mode="w+")
        self.codegen = vcd_codes()
        # Insertion order is the canonical signal ordering (DUID based when
        # driven by the simulator). Keeping it stable makes the produced file
        # deterministic across runs and bounds memory to active signals.
        self.codes = OrderedDict()
        self.signal_values = dict()
        self.signal_sizes = dict()
        self.t = 0
        self.last_delay_written = None
        self._selection_locked = signals is not None
        self._timestream_started = False

        if signals is not None:
            for signal in signals:
                self._register(signal)

    def _register(self, signal):
        """Allocate a VCD code and record the power-up value of a signal.

        Registering up front ensures signals that keep a non-zero reset value
        and never change still appear in the header and the ``$dumpvars``
        section.
        """
        if signal not in self.codes:
            self.codes[signal] = next(self.codegen)
            self.signal_sizes[signal] = self._signal_size(signal)
            self.signal_values[signal] = signal.reset.value

    def _get_code(self, signal):
        try:
            code = self.codes[signal]
        except KeyError:
            code = next(self.codegen)
            self.codes[signal] = code
            self.signal_sizes[signal] = self._signal_size(signal)
        return code

    @staticmethod
    def _signal_size(signal):
        if hasattr(signal, "_enumeration"):
            return max(len(v) for v in signal._enumeration.values()) * 8
        return len(signal)

    def _scope_path(self, signal):
        """Return the hierarchical (scopes, leaf_name) location of a signal.

        The backtrace alternates variable-name and class-name frames:
        ``(var, cls, var, cls, ..., signal_name)``. Only the variable-name
        frames describe the instance path, so the class frames are skipped.
        Signals carrying a ``name_override`` (e.g. clock/reset ports) are
        emitted at the root scope so their public names stay untouched.
        """
        if signal.name_override is not None:
            return [], signal.name_override

        backtrace = signal.backtrace
        if not backtrace:
            return [], "signal"
        # The backtrace alternates variable-name (odd index) and class-name
        # (even index) frames. The variable frames walk from the DUT variable
        # (the first one) down the instance path to the signal's own name (the
        # last one).
        leaf_name = backtrace[-1][0]
        variable_frames = [name for name, number in backtrace[1::2]]
        scopes = variable_frames[:-1]
        # The leading variable frame names the DUT instance, which the
        # wrapping module scope already represents. Collapse it when it is
        # present: submodule signals keep their remaining owning scopes, and
        # a signal defined directly in the DUT (whose sole scope is the DUT
        # itself) lands at the wrapping root scope. A selected submodule
        # signal starts with its own instance name, not the DUT name, so it
        # is never collapsed and keeps its owning instance.
        if (self.module_name and self.root_name is not None
                and scopes and scopes[0] == self.root_name):
            scopes = scopes[1:]
        return scopes, leaf_name

    def _write_primitive_value(self, f, signal, value):
        l = self.signal_sizes.get(signal, len(signal))
        if value < 0:
            value += 2**l
        if l > 1:
            fmtstr = "b{:0" + str(l) + "b} {}\n"
        else:
            fmtstr = "{}{}\n"
        code = self._get_code(signal)
        f.write(fmtstr.format(value, code))

    def _write_enum_value(self, f, signal, value):
        val = "b"
        for c in signal._enumeration[value].encode():
            val += "{:08b}".format(c)
        code = self._get_code(signal)
        f.write("{} {}\n".format(val, code))

    def _write_value(self, f, signal, value):
        if hasattr(signal, "_enumeration"):
            self._write_enum_value(f, signal, value)
        else:
            self._write_primitive_value(f, signal, value)

    def _write_hierarchical_header(self, out):
        # Build a tree of scopes from the selected signals' instance paths.
        # Children and leaves keep insertion order, which follows the DUID
        # ordering established by the simulator, so the file is identical
        # across runs with the same hierarchy configuration.
        root = {}
        leaves = {}
        for signal in self.codes:
            scopes, leaf_name = self._scope_path(signal)
            node = root
            for scope in scopes:
                node = node.setdefault(scope, {})
            leaves.setdefault(id(node), []).append((leaf_name, signal))

        def emit(node):
            for scope, child in node.items():
                out.write("$scope module {name} $end\n".format(name=scope))
                emit(child)
                out.write("$upscope $end\n")
            for leaf_name, signal in leaves.get(id(node), []):
                code = self.codes[signal]
                size = self.signal_sizes[signal]
                out.write("$var wire {size} {code} {name} $end\n"
                          .format(size=size, code=code, name=leaf_name))

        emit(root)

    def _write_flat_header(self, out):
        ns = build_namespace(self.codes.keys())
        for signal, code in self.codes.items():
            name = ns.get_name(signal)
            size = self.signal_sizes[signal]
            out.write("$var wire {size} {code} {name} $end\n"
                      .format(name=name, code=code, size=size))

    def set(self, signal, value):
        if self._selection_locked and signal not in self.codes:
            # Only signals selected up front are traced; values of any other
            # signal must not leak into the dump.
            return
        if signal not in self.signal_values:
            self._register(signal)
        if signal not in self.signal_values or self.signal_values[signal] != value:
            # Before the simulation clock advances, every value is still a
            # time-zero (initial) value: update the recorded value instead of
            # emitting a body change, so it lands in $dumpvars exactly once.
            if not self._timestream_started:
                self.signal_values[signal] = value
            else:
                self._write_value(self.buffer_file, signal, value)
                self.signal_values[signal] = value

    def delay(self, delay):
        self.t += delay
        if delay > 0 and self.last_delay_written != self.t:
            self._timestream_started = True
            self.buffer_file.write("#{}\n".format(self.t))
            self.last_delay_written = self.t

    def close(self):
        out = open(self.filename, "w")
        try:
            if self.module_name:
                out.write("$scope module {name} $end\n".format(name=self.module_name))
            if self.hierarchical:
                self._write_hierarchical_header(out)
            else:
                self._write_flat_header(out)
            if self.module_name:
                out.write("$enddefinitions $end\n")
            out.write("$dumpvars\n")
            for signal in self.codes.keys():
                self._write_value(out, signal, self.signal_values[signal])
            out.write("$end\n")

            self.buffer_file.seek(0)
            if self.last_delay_written is not None:
                out.write("#0\n")
            shutil.copyfileobj(self.buffer_file, out)
            self.buffer_file.close()
        finally:
            out.close()


class DummyVCDWriter:
    def set(self, signal, value):
        pass

    def delay(self, delay):
        pass

    def close(self):
        pass
