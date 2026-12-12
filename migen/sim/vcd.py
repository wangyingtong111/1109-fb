"""VCD writers for Migen simulation traces.

The historical two-argument ``VCDWriter(filename, module_name=...)`` usage
continues to produce the original flat, namespace-disambiguated output.
Hierarchical output is enabled by supplying a module tree or an explicit
signal-to-instance-path layout.  In hierarchical mode every signal is declared
inside nested ``$scope`` blocks, while power-on values are always written to
the ``$dumpvars`` section and time markers are emitted only when a value
changes at a new simulation time.
"""

from collections import OrderedDict
import collections.abc
import os
import re
import shutil
import tempfile
from itertools import count

from migen.fhdl.module import Module
from migen.fhdl.namer import build_namespace
from migen.fhdl.structure import Signal


def vcd_codes():
    codechars = [chr(i) for i in range(33, 127)]
    for n in count():
        q, r = divmod(n, len(codechars))
        code = codechars[r]
        while q > 0:
            q, r = divmod(q, len(codechars))
            code = codechars[r] + code
        yield code


def sanitize_vcd_name(name, fallback="signal"):
    """Return an ASCII name safe for use as a VCD scope or variable."""
    if name is None:
        return fallback
    characters = []
    for character in str(name):
        if (("a" <= character <= "z") or ("A" <= character <= "Z")
                or ("0" <= character <= "9") or character == "_"):
            characters.append(character)
        else:
            characters.append("_")
    result = "".join(characters)
    if not result or "0" <= result[0] <= "9":
        result = "_" + result
    return result or fallback


def coerce_scope_path(path, root_name=None):
    """Normalize a scope path to sanitized components below the root scope."""
    if path is None:
        return ()
    if isinstance(path, str):
        parts = [part for part in re.split(r"[./]+", path) if part]
    elif isinstance(path, collections.abc.Iterable):
        parts = []
        for part in path:
            if isinstance(part, (tuple, list)) and part:
                parts.append(str(part[0]))
            else:
                parts.append(str(part))
    else:
        parts = [str(path)]

    parts = [sanitize_vcd_name(part) for part in parts]
    root = sanitize_vcd_name(root_name) if root_name else None
    if root and parts and parts[0] == root:
        parts = parts[1:]
    return tuple(parts)


def infer_leaf_name(signal, fallback="signal"):
    """Best local leaf name for a signal from its override or backtrace."""
    override = getattr(signal, "name_override", None)
    if override:
        return sanitize_vcd_name(override, fallback)
    for entry in reversed(getattr(signal, "backtrace", None) or ()):
        if isinstance(entry, tuple) and entry and isinstance(entry[0], str) and entry[0]:
            return sanitize_vcd_name(entry[0], fallback)
    return sanitize_vcd_name(fallback)


def reset_value(signal):
    reset = getattr(signal, "reset", 0)
    return getattr(reset, "value", reset)


def flatten_signals(selection):
    """Flatten a Signal, Record-like object, or nested iterable of signals."""
    if isinstance(selection, Signal):
        return [selection]
    if hasattr(selection, "iter_flat"):
        result = []
        for item in selection.iter_flat():
            signal = item[0] if isinstance(item, tuple) else item
            result.extend(flatten_signals(signal))
        return result
    if isinstance(selection, collections.abc.Iterable) and not isinstance(
            selection, (str, bytes)):
        result = []
        for item in selection:
            result.extend(flatten_signals(item))
        return result
    raise TypeError("VCD signal selection must be a Signal, Record, or "
                    "iterable of signals")


def _find_attribute_name(module, target):
    for name, value in vars(module).items():
        if not name.startswith("_") and value is target:
            return name
    return None


def build_instance_tree(root_module):
    """Build the live Module instance tree used for VCD scope ownership."""
    def unique_child_name(parent, base):
        used = {child["name"] for child in parent["children"].values()}
        name = base
        suffix = 2
        while name in used:
            name = "{}_{}".format(base, suffix)
            suffix += 1
        return name

    def walk(module, path):
        node = {"name": path[-1] if path else None,
                "path": tuple(path), "module": module, "children": OrderedDict()}
        for instance_name, child in list(getattr(module, "_submodules", None) or []):
            if not isinstance(child, Module):
                continue
            raw_name = instance_name or _find_attribute_name(module, child) \
                or type(child).__name__
            base_name = sanitize_vcd_name(raw_name, "submodule")
            child_name = unique_child_name(node, base_name)
            child_node = walk(child, path + [child_name])
            node["children"][child_name] = child_node
        return node

    root = walk(root_module, [])
    return root


def iter_tree_nodes(node):
    yield node
    for child in node["children"].values():
        yield from iter_tree_nodes(child)


def _iter_attribute_signals(value, leaf_name, seen):
    if isinstance(value, Signal):
        yield value, leaf_name or infer_leaf_name(value)
        return
    if isinstance(value, Module) or isinstance(value, type):
        return
    if id(value) in seen:
        return
    seen.add(id(value))

    if hasattr(value, "iter_flat"):
        for item in value.iter_flat():
            signal = item[0] if isinstance(item, tuple) else item
            if isinstance(signal, Signal):
                yield signal, infer_leaf_name(signal)
        return

    if isinstance(value, dict):
        items = value.items()
    elif isinstance(value, (list, tuple, set, frozenset)):
        items = enumerate(value)
    elif hasattr(value, "__dict__"):
        items = ((name, child) for name, child in vars(value).items()
                 if not name.startswith("_"))
    else:
        return

    for key, child in items:
        key_name = str(key)
        child_leaf = "{}_{}".format(leaf_name, key_name) if leaf_name else sanitize_vcd_name(key_name)
        yield from _iter_attribute_signals(child, child_leaf, seen)


def map_module_signals(root_module, signals):
    """Map selected signals to ``(scope_path_below_root, leaf_name)``."""
    tree = build_instance_tree(root_module)
    attachments = OrderedDict()
    for node in iter_tree_nodes(tree):
        module = node["module"]
        path = node["path"]
        for attribute, value in list(vars(module).items()):
            if attribute.startswith("_") or isinstance(value, Module):
                continue
            leaf_hint = sanitize_vcd_name(attribute)
            for signal, leaf in _iter_attribute_signals(value, leaf_hint, set()):
                attachments.setdefault(signal, []).append((path, leaf))

    mapping = OrderedDict()
    for signal in signals:
        candidates = attachments.get(signal)
        if not candidates:
            mapping[signal] = ((), infer_leaf_name(signal))
            continue

        preferred = set()
        override = getattr(signal, "name_override", None)
        if override:
            preferred.add(sanitize_vcd_name(override))
        for entry in getattr(signal, "backtrace", None) or ():
            if isinstance(entry, tuple) and entry and isinstance(entry[0], str):
                preferred.add(sanitize_vcd_name(entry[0]))

        def rank(candidate):
            path, leaf = candidate
            return (sanitize_vcd_name(leaf) in preferred, len(path))

        mapping[signal] = max(candidates, key=rank)
    return mapping


class VCDWriter:
    def __init__(self, filename, module_name=None, hierarchy=None, paths=None,
                 selection=None, signals=None, module=None, hierarchical=None,
                 timescale=None, names=None):
        self.filename = filename
        self.module_name = module_name
        self.root_name = module_name
        self.buffer_file = tempfile.TemporaryFile(
            dir=os.path.dirname(filename) or None, mode="w+",
            encoding="ascii", newline="\n")
        self.codegen = vcd_codes()
        self.codes = OrderedDict()
        self.signal_values = dict()
        self.initial_values = OrderedDict()
        self.entries = OrderedDict()
        self.selection = None if selection is None else set(selection)
        self.t = 0
        self._marker_time = 0
        self._closed = False
        self.timescale = timescale

        explicit_layout = hierarchy if hierarchy is not None else paths
        if hierarchical is None:
            hierarchical = explicit_layout is not None or module is not None
        self.hierarchical = bool(hierarchical)

        if self.hierarchical:
            if explicit_layout is not None:
                self._configure_layout(explicit_layout)
            elif module is not None:
                trace = list(signals) if signals is not None else []
                mapping = map_module_signals(module, trace)
                for signal in trace:
                    path, leaf = mapping[signal]
                    self.add_signal(signal, path=path, name=leaf)
            elif signals is not None:
                for signal in signals:
                    self.add_signal(signal)
            if names:
                for signal, leaf_name in names.items():
                    if signal in self.entries:
                        path, _old_leaf = self.entries[signal]
                        self.entries[signal] = (path, sanitize_vcd_name(leaf_name))
        elif signals is not None:
            for signal in signals:
                self._get_code(signal)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()

    def _get_code(self, signal):
        try:
            return self.codes[signal]
        except KeyError:
            code = next(self.codegen)
            self.codes[signal] = code
            return code

    def _layout_parts(self, signal, layout):
        if isinstance(layout, str):
            parts = [part for part in re.split(r"[./]+", layout) if part]
        elif isinstance(layout, collections.abc.Iterable):
            parts = []
            for part in layout:
                if isinstance(part, (tuple, list)) and part:
                    parts.append(str(part[0]))
                else:
                    parts.append(str(part))
        else:
            parts = [str(layout)]

        inferred = infer_leaf_name(signal)
        if parts:
            last = sanitize_vcd_name(parts[-1])
            if last == inferred or re.fullmatch(re.escape(inferred) + r"\d+", last):
                return tuple(parts[:-1]), parts[-1]
        return tuple(parts), None

    def _configure_layout(self, layout):
        if isinstance(layout, dict):
            items = list(layout.items())
            for signal, signal_layout in items:
                path, leaf_name = self._layout_parts(signal, signal_layout)
                self.add_signal(signal, path=path, name=leaf_name)
            return

        for entry in layout:
            if isinstance(entry, tuple) and len(entry) == 2:
                signal, signal_layout = entry
                path, leaf_name = self._layout_parts(signal, signal_layout)
                self.add_signal(signal, path=path, name=leaf_name)
            elif isinstance(entry, tuple) and len(entry) >= 3:
                signal, path, leaf_name = entry[0], entry[1], entry[2]
                self.add_signal(signal, path=path, name=leaf_name)

    def add_signal(self, signal, path=None, name=None, initial=None):
        """Register a signal at a scope path below the root VCD scope."""
        if signal in self.entries:
            return self.codes[signal]

        self.hierarchical = True
        if self.root_name is None:
            self.root_name = "top"
        scope_path = coerce_scope_path(path, self.root_name)
        leaf_name = sanitize_vcd_name(name if name is not None else infer_leaf_name(signal))
        self.entries[signal] = (scope_path, leaf_name)
        code = self._get_code(signal)
        if initial is None:
            initial = reset_value(signal)
        self.initial_values[signal] = initial
        self.signal_values[signal] = initial
        return code

    register_signal = add_signal
    register = add_signal

    def _value_size(self, signal):
        if hasattr(signal, "_enumeration"):
            return max(len(value) for value in signal._enumeration.values()) * 8
        return len(signal)

    def _write_primitive_value(self, output, signal, value):
        width = len(signal)
        if value < 0:
            value += 2 ** width
        if width > 1:
            format_string = "b{:0" + str(width) + "b} {}\n"
        else:
            format_string = "{}{}\n"
        output.write(format_string.format(value, self._get_code(signal)))

    def _write_enum_value(self, output, signal, value):
        encoded = "b"
        for character in signal._enumeration[value].encode():
            encoded += "{:08b}".format(character)
        output.write("{} {}\n".format(encoded, self._get_code(signal)))

    def _write_value(self, output, signal, value):
        if hasattr(signal, "_enumeration"):
            self._write_enum_value(output, signal, value)
        else:
            self._write_primitive_value(output, signal, value)

    def _write_event(self, signal, value):
        if self._marker_time != self.t:
            self.buffer_file.write("#{}\n".format(self.t))
            self._marker_time = self.t
        self._write_value(self.buffer_file, signal, value)

    def set(self, signal, value):
        if self.selection is not None and signal not in self.selection:
            return

        if self.hierarchical:
            if signal not in self.entries:
                return
            if self.signal_values.get(signal) == value:
                return
            self.signal_values[signal] = value
            self._write_event(signal, value)
            return

        if signal not in self.signal_values or self.signal_values[signal] != value:
            self._write_value(self.buffer_file, signal, value)
            self.signal_values[signal] = value

    def delay(self, delay):
        self.t += delay
        if not self.hierarchical:
            self.buffer_file.write("#{}\n".format(self.t))

    def flush(self):
        """Events are streamed immediately; this is a compatibility hook."""
        return None

    def _write_var(self, output, signal, name):
        output.write("$var wire {size} {code} {name} $end\n".format(
            size=self._value_size(signal), code=self._get_code(signal), name=name))

    def _write_flat_header(self, output):
        if self.module_name:
            output.write("$scope module {name} $end\n".format(name=self.module_name))
        namespace = build_namespace(list(self.codes.keys()))
        for signal, code in self.codes.items():
            self._write_var(output, signal, namespace.get_name(signal))
        if self.module_name:
            output.write("$enddefinitions $end\n")

    def _write_scope_tree(self, output, node):
        used_names = set()
        for signal, leaf_name in node["vars"]:
            name = leaf_name
            if name in used_names:
                name = "{}{}".format(leaf_name, signal.duid)
            used_names.add(name)
            self._write_var(output, signal, name)
        for child_name, child in node["children"].items():
            output.write("$scope module {name} $end\n".format(name=child_name))
            self._write_scope_tree(output, child)
            output.write("$upscope $end\n")

    def _write_hierarchical_header(self, output):
        root = {"vars": [], "children": OrderedDict()}
        for signal, (path, leaf_name) in self.entries.items():
            node = root
            for scope_name in path:
                node = node["children"].setdefault(
                    scope_name, {"vars": [], "children": OrderedDict()})
            node["vars"].append((signal, leaf_name))

        if self.root_name:
            output.write("$scope module {name} $end\n".format(
                name=sanitize_vcd_name(self.root_name, "top")))
        self._write_scope_tree(output, root)
        if self.root_name:
            output.write("$upscope $end\n")
        output.write("$enddefinitions $end\n")

    def _write_header(self, output):
        if self.timescale:
            output.write("$timescale {timescale} $end\n".format(timescale=self.timescale))
        if self.hierarchical:
            self._write_hierarchical_header(output)
        else:
            self._write_flat_header(output)

    def close(self):
        if self._closed:
            return
        self._closed = True

        output = open(self.filename, "w", encoding="ascii", newline="\n")
        try:
            self._write_header(output)
            output.write("$dumpvars\n")
            if self.hierarchical:
                for signal in self.entries:
                    value = self.initial_values.get(signal, reset_value(signal))
                    self._write_value(output, signal, value)
            else:
                for signal in self.codes.keys():
                    self._write_value(output, signal, reset_value(signal))
            output.write("$end\n")
            output.write("#0\n")

            self.buffer_file.flush()
            self.buffer_file.seek(0)
            shutil.copyfileobj(self.buffer_file, output)
        finally:
            output.close()
            self.buffer_file.close()


class DummyVCDWriter:
    def __init__(self, *args, **kwargs):
        pass

    def set(self, signal, value):
        pass

    def delay(self, delay):
        pass

    def flush(self):
        pass

    def add_signal(self, *args, **kwargs):
        pass

    register_signal = add_signal
    register = add_signal

    def close(self):
        pass


HierarchicalVCDWriter = VCDWriter
