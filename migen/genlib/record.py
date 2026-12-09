from migen.fhdl.structure import *
from migen.fhdl.tracer import get_obj_var_name

from functools import reduce
from operator import or_


(DIR_NONE, DIR_S_TO_M, DIR_M_TO_S) = range(3)

# Possible layout elements:
#   1. (name, size)
#   2. (name, size, direction)
#   3. (name, sublayout)
# size can be an int, or a (int, bool) tuple for signed numbers
# sublayout must be a list


def set_layout_parameters(layout, **layout_dict):
    def resolve(p):
        if isinstance(p, str):
            try:
                return layout_dict[p]
            except KeyError:
                return p
        else:
            return p

    r = []
    for f in layout:
        if isinstance(f[1], (int, tuple, str)):  # cases 1/2
            if len(f) == 3:
                r.append((f[0], resolve(f[1]), f[2]))
            else:
                r.append((f[0], resolve(f[1])))
        elif isinstance(f[1], list):  # case 3
            r.append((f[0], set_layout_parameters(f[1], **layout_dict)))
        else:
            raise TypeError
    return r


def layout_len(layout):
    r = 0
    for f in layout:
        if isinstance(f[1], (int, tuple)):  # cases 1/2
            if len(f) == 3:
                fname, fsize, fdirection = f
            else:
                fname, fsize = f
        elif isinstance(f[1], list):  # case 3
            fname, fsublayout = f
            fsize = layout_len(fsublayout)
        else:
            raise TypeError
        if isinstance(fsize, tuple):
            r += fsize[0]
        else:
            r += fsize
    return r


def layout_get(layout, name):
    for f in layout:
        if f[0] == name:
            return f
    raise KeyError(name)


def layout_partial(layout, *elements):
    r = []
    for path in elements:
        path_s = path.split("/")
        last = path_s.pop()
        copy_ref = layout
        insert_ref = r
        for hop in path_s:
            name, copy_ref = layout_get(copy_ref, hop)
            try:
                name, insert_ref = layout_get(insert_ref, hop)
            except KeyError:
                new_insert_ref = []
                insert_ref.append((hop, new_insert_ref))
                insert_ref = new_insert_ref
        insert_ref.append(layout_get(copy_ref, last))
    return r


class Record:
    def __init__(self, layout, name=None, **kwargs):
        self.name = get_obj_var_name(name, "")
        self.layout = layout

        if self.name:
            prefix = self.name + "_"
        else:
            prefix = ""
        for f in self.layout:
            if isinstance(f[1], (int, tuple)):  # cases 1/2
                if(len(f) == 3):
                    fname, fsize, fdirection = f
                else:
                    fname, fsize = f
                finst = Signal(fsize, name=prefix + fname, **kwargs)
            elif isinstance(f[1], list):  # case 3
                fname, fsublayout = f
                finst = Record(fsublayout, prefix + fname, **kwargs)
            else:
                raise TypeError
            setattr(self, fname, finst)

    def eq(self, other):
        return [getattr(self, f[0]).eq(getattr(other, f[0]))
          for f in self.layout if hasattr(other, f[0])]

    def iter_flat(self):
        for path, signal, direction in self.iter_flat_paths():
            yield signal, direction

    def iter_flat_paths(self, _prefix=""):
        """Iterate over all leaf fields as (path, signal, direction) tuples.

        The path uniquely identifies a field within the record hierarchy
        using "/" as separator (e.g. "position/x"), so fields sharing the
        same short name in different groups stay distinct.
        """
        for f in self.layout:
            e = getattr(self, f[0])
            path = _prefix + f[0]
            if isinstance(e, Signal):
                if len(f) == 3:
                    yield path, e, f[2]
                else:
                    yield path, e, DIR_NONE
            elif isinstance(e, Record):
                yield from e.iter_flat_paths(path + "/")
            else:
                raise TypeError

    def flatten(self):
        return [signal for signal, direction in self.iter_flat()]

    def raw_bits(self):
        return Cat(*self.flatten())

    @staticmethod
    def _resolve_selection(paths, groups, entries, kind):
        selected = set()
        for entry in entries:
            if entry in paths:
                selected.add(entry)
                continue
            if entry in groups:
                selected |= groups[entry]
                continue
            units = [u for u in list(paths) + list(groups)
                     if u.rsplit("/", 1)[-1] == entry]
            if not units:
                raise KeyError("Unknown field '{}' in {} selection".format(
                    entry, kind))
            if len(units) > 1:
                raise ValueError(
                    "Ambiguous field '{}' in {} selection matches {}; "
                    "use a full path".format(entry, kind, sorted(units)))
            unit = units[0]
            selected |= groups.get(unit, {unit})
        return selected

    def connect(self, *slaves, keep=None, omit=None):
        """Connect this record (master) to slave records.

        Fields are matched between records by their full hierarchical
        path, so reordering declarations in one record's layout never
        changes which physical signals are connected.

        `keep` and `omit` select a subset of the hierarchy to connect.
        Entries may be full paths ("position/x"), group paths selecting a
        whole subtree ("position"), or short names ("x") provided they
        resolve to exactly one field or group in the whole hierarchy.
        Unknown or ambiguous entries raise KeyError or ValueError.

        Fields with direction DIR_M_TO_S are driven from this record to
        every slave; fields with direction DIR_S_TO_M are driven from the
        OR of all slaves into this record. Missing fields, direction
        conflicts and width mismatches raise an exception instead of
        silently producing a misconnected netlist.
        """
        master_fields = dict((path, (signal, direction))
            for path, signal, direction in self.iter_flat_paths())
        slave_fields = [dict((path, (signal, direction))
            for path, signal, direction in slave.iter_flat_paths())
            for slave in slaves]

        groups = dict()
        for path in master_fields:
            parts = path.split("/")
            for i in range(1, len(parts)):
                groups.setdefault("/".join(parts[:i]), set()).add(path)

        if keep is None:
            selected = set(master_fields)
        else:
            if isinstance(keep, str):
                keep = [keep]
            selected = self._resolve_selection(
                master_fields, groups, keep, "keep")
        if omit is not None:
            if isinstance(omit, str):
                omit = [omit]
            selected -= self._resolve_selection(
                master_fields, groups, omit, "omit")

        r = []
        for path, (m_signal, m_direction) in master_fields.items():
            if path not in selected:
                continue
            if m_direction == DIR_NONE:
                raise TypeError(
                    "Cannot connect field '{}' with no direction".format(path))
            s_signals = []
            for slave, fields in zip(slaves, slave_fields):
                if path not in fields:
                    raise KeyError(
                        "Slave record {} has no field '{}'".format(slave, path))
                s_signal, s_direction = fields[path]
                if s_direction != m_direction:
                    raise ValueError(
                        "Direction mismatch on field '{}'".format(path))
                if len(s_signal) != len(m_signal):
                    raise ValueError(
                        "Width mismatch on field '{}' ({} vs {} bits)".format(
                            path, len(m_signal), len(s_signal)))
                s_signals.append(s_signal)
            if m_direction == DIR_M_TO_S:
                r += [s_signal.eq(m_signal) for s_signal in s_signals]
            elif m_direction == DIR_S_TO_M:
                r.append(m_signal.eq(reduce(or_, s_signals)))
            else:
                raise TypeError(
                    "Unknown direction for field '{}'".format(path))
        return r

    def connect_flat(self, *slaves):
        """Connect all fields, matched by full hierarchical path.

        Equivalent to `connect` with all fields kept; declaration order
        differences between the records do not affect the pairing.
        """
        return self.connect(*slaves)

    def __len__(self):
        return layout_len(self.layout)

    def __repr__(self):
        return "<Record " + ":".join(f[0] for f in self.layout) + " at " + hex(id(self)) + ">"
