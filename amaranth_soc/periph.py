from collections import OrderedDict
from collections.abc import Mapping
from weakref import ref as weak_ref

from amaranth.utils import bits_for

from .memory import MemoryMap
from . import event


__all__ = [
    "ConstantError", "ConstantEntry",
    "ConstantValue", "ConstantBool", "ConstantInt", "ConstantMap", "PeripheralInfo",
]


# Registry associating a memory map with the :class:`PeripheralInfo` describing it. Both the
# memory map and the peripheral info are held weakly, so that the registry never creates a
# reference cycle and never keeps either object alive. Entries are removed automatically by the
# weak reference finalizers once either object is collected.
_peripheral_infos = {}


def _register_info(memory_map, info):
    map_id = id(memory_map)

    def discard(_ref):
        # An id may be reused after the referent is collected; only remove the entry while it
        # still refers to the dead object.
        holder = _peripheral_infos.get(map_id)
        if holder is not None and (holder[0]() is None or holder[1]() is None):
            del _peripheral_infos[map_id]

    _peripheral_infos[map_id] = (weak_ref(memory_map, discard), weak_ref(info, discard))


def _lookup_info(memory_map):
    holder = _peripheral_infos.get(id(memory_map))
    if holder is None:
        return None
    map_ref, info_ref = holder
    info = info_ref()
    if map_ref() is None or info is None:
        del _peripheral_infos[id(memory_map)]
        return None
    return info


class ConstantError(ValueError):
    """Constant metadata error.

    Raised when a constant declaration is not consistent with its own width and signedness, or
    when a set of constant declarations cannot be exported. The error message identifies the full
    peripheral path and the name of the declaration that is invalid.
    """


class ConstantValue:
    def validate(self, *, path=None):
        """Check that the declaration is consistent with its own interpretation.

        This method is overridden by the concrete constant types. It is a no-op for declarations
        that are always valid, and raises :class:`ConstantError` otherwise.

        Parameters
        ----------
        path : tuple of str
            Full peripheral path of the constant, used to localize the error. Optional.
        """
        return

    @staticmethod
    def _describe(path):
        if path:
            return "constant " + ".".join(
                ".".join(str(part) for part in name) if not isinstance(name, (str, int))
                else str(name)
                for name in path)
        return "constant"


class ConstantBool(ConstantValue):
    """Boolean constant.

    Parameters
    ----------
    value : bool
        Constant value.
    """
    def __init__(self, value):
        if not isinstance(value, bool):
            raise TypeError(f"Value must be a bool, not {value!r}")
        self._value = value

    @property
    def value(self):
        return self._value

    def __repr__(self):
        return f"ConstantBool({self.value})"


class ConstantInt(ConstantValue):
    """Integer constant.

    The value is kept together with its declared width and signedness, so that downstream tools
    interpreting constants by their width (e.g. firmware header generators) recover the exact
    meaning of the declaration instead of guessing it from its bit pattern. A declaration whose
    value cannot be represented using its own width and signedness is accepted at construction
    time for backwards compatibility, but is reported by :meth:`validate` (and by any metadata
    query) with the full peripheral path of the declaration.

    Parameters
    ----------
    value : int
        Constant value.
    width : int
        Width in bits. Optional. ``bits_for(value)`` by default.
    signed : bool
        Signedness. Optional. ``value < 0`` by default.
    """
    def __init__(self, value, *, width=None, signed=None):
        if not isinstance(value, int):
            raise TypeError(f"Value must be an integer, not {value!r}")
        self._value = value

        if width is None:
            width = bits_for(value)
        if not isinstance(width, int):
            raise TypeError(f"Width must be an integer, not {width!r}")
        if width < bits_for(value):
            raise ValueError(f"Width must be greater than or equal to the number of bits needed "
                             f"to represent {value}")
        self._width = width

        if signed is None:
            signed = value < 0
        if not isinstance(signed, bool):
            raise TypeError(f"Signedness must be a bool, not {signed!r}")
        self._signed = signed

    @property
    def value(self):
        return self._value

    @property
    def width(self):
        return self._width

    @property
    def signed(self):
        return self._signed

    @property
    def min(self):
        """Smallest value representable using the declared width and signedness."""
        if self._signed:
            return -(1 << (self._width - 1))
        return 0

    @property
    def max(self):
        """Largest value representable using the declared width and signedness."""
        if self._signed:
            return (1 << (self._width - 1)) - 1
        return (1 << self._width) - 1

    def validate(self, *, path=None):
        """Check that ``value`` fits in the declared width and signedness.

        Parameters
        ----------
        path : tuple of str
            Full peripheral path of the constant, used to localize the error. Optional.

        Exceptions
        ----------
        Raises :class:`ConstantError` if the value cannot be represented using its own width and
        signedness.
        """
        if not (self.min <= self._value <= self.max):
            if self._signed:
                kind = "a signed"
            else:
                kind = "an unsigned"
            raise ConstantError(
                f"{self._describe(path)} = {self._value} cannot be represented as {kind} "
                f"{self._width}-bit integer (valid range: {self.min}..{self.max})")

    def __repr__(self):
        return f"ConstantInt({self.value}, width={self.width}, signed={self.signed})"


class ConstantMap(Mapping):
    """Named constant map.

    A read-only container for named constants. Keys are iterated in insertion order.

    Parameters
    ----------
    **constants : dict(str : :class:`ConstantValue`)
        Named constants.

    Examples
    --------
    >>> ConstantMap(RX_FIFO_DEPTH=16)
    ConstantMap([('RX_FIFO_DEPTH', ConstantInt(16, width=5, signed=False))])
    """
    def __init__(self, **constants):
        self._storage = OrderedDict()
        for key, value in constants.items():
            if isinstance(value, bool):
                value = ConstantBool(value)
            if isinstance(value, int):
                value = ConstantInt(value)
            if not isinstance(value, ConstantValue):
                raise TypeError(f"Constant value must be an instance of ConstantValue, not "
                                f"{value!r}")
            self._storage[key] = value

    def __getitem__(self, key):
        return self._storage[key]

    def __iter__(self):
        yield from self._storage

    def __len__(self):
        return len(self._storage)

    def validate(self, *, path=None):
        """Check every declaration of this map.

        Parameters
        ----------
        path : tuple of str
            Full peripheral path of the peripheral owning the map, used to localize the error.
            Optional.

        Exceptions
        ----------
        Raises :class:`ConstantError` for the first declaration whose value cannot be represented
        using its own width and signedness. The error names both the declaration and the full
        peripheral path.
        """
        for name, constant in self._storage.items():
            constant_path = (*path, name) if path is not None else (name,)
            constant.validate(path=constant_path)

    def __repr__(self):
        return f"ConstantMap({list(self._storage.items())})"


class ConstantEntry:
    """A constant declaration located in the peripheral hierarchy.

    Parameters
    ----------
    path : tuple of :class:`MemoryMap.Name`
        Full peripheral path of the peripheral owning the constant, as reported by
        :meth:`MemoryMap.all_resources`.
    name : str
        Name of the constant within the constant map of the peripheral.
    constant : :class:`ConstantValue`
        The constant declaration, preserving its value, width and signedness.
    """
    def __init__(self, path, name, constant):
        self._path     = tuple(path)
        self._name     = name
        self._constant = constant

    @property
    def path(self):
        """Path of the peripheral owning the constant."""
        return self._path

    @property
    def name(self):
        """Name of the constant declaration."""
        return self._name

    @property
    def constant(self):
        """The constant declaration, with its declared width and signedness."""
        return self._constant

    @property
    def declaration_path(self):
        """Full path of the declaration: the peripheral path followed by the constant name."""
        return (*self._path, self._name)

    def validate(self):
        """Check the declaration.

        Exceptions
        ----------
        Raises :class:`ConstantError` if the value cannot be represented using its own width and
        signedness. The error names the full peripheral path and the declaration.
        """
        self._constant.validate(path=self.declaration_path)

    def __iter__(self):
        # Provide ``path, name, constant`` tuple-style access for convenient unpacking.
        yield self._path
        yield self._name
        yield self._constant

    def __eq__(self, other):
        if not isinstance(other, ConstantEntry):
            return NotImplemented
        return (self._path == other._path and self._name == other._name and
                self._constant == other._constant)

    def __repr__(self):
        return f"ConstantEntry({self._path!r}, {self._name!r}, {self._constant!r})"


class PeripheralInfo:
    """Peripheral metadata.

    A unified description of the local resources of a peripheral. It may be queried in order to
    recover its memory windows, CSR registers, event sources and configuration constants.

    A :class:`PeripheralInfo` is associated with its :class:`MemoryMap`, so that the constant
    declarations of subordinate peripherals (located behind bus windows) can be discovered and
    exported together with the local ones. Each declaration keeps the width and signedness it was
    created with, and values that do not fit their own declared range are reported together with
    the full peripheral path of the offending declaration.

    Parameters
    ----------
    memory_map : :class:`MemoryMap`
        Memory map of the peripheral.
    irq : :class:`event.Source`
        IRQ line of the peripheral. Optional.
    constant_map : :class:`ConstantMap`
        Constant map of the peripheral. Optional.
    """
    __slots__ = ("_memory_map", "_irq", "_constant_map", "__weakref__")

    def __init__(self, *, memory_map, irq=None, constant_map=None):
        if not isinstance(memory_map, MemoryMap):
            raise TypeError(f"Memory map must be an instance of MemoryMap, not {memory_map!r}")
        memory_map.freeze()
        self._memory_map = memory_map

        if irq is not None and not isinstance(irq, event.Source):
            raise TypeError(f"IRQ line must be an instance of event.Source, not {irq!r}")
        self._irq = irq

        if constant_map is None:
            constant_map = ConstantMap()
        if not isinstance(constant_map, ConstantMap):
            raise TypeError(f"Constant map must be an instance of ConstantMap, not "
                            f"{constant_map!r}")
        self._constant_map = constant_map

        _register_info(memory_map, self)

    @property
    def memory_map(self):
        """Memory map.

        Return value
        ------------
        A :class:`MemoryMap` describing the local address space of the peripheral.
        """
        return self._memory_map

    @property
    def irq(self):
        """IRQ line.

        Return value
        ------------
        An :class:`event.Source` used by the peripheral to request interrupts. If provided, its
        event map describes local events.

        Exceptions
        ----------
        Raises :exn:`NotImplementedError` if the peripheral info does not have an IRQ line.
        """
        if self._irq is None:
            raise NotImplementedError("Peripheral info does not have an IRQ line")
        return self._irq

    @property
    def constant_map(self):
        """Constant map.

        Return value
        ------------
        A :class:`ConstantMap` containing configuration constants of the peripheral.
        """
        return self._constant_map

    @staticmethod
    def from_memory_map(memory_map):
        """Look up the peripheral metadata attached to a memory map.

        Parameters
        ----------
        memory_map : :class:`MemoryMap`
            Memory map previously passed to a :class:`PeripheralInfo`.

        Return value
        ------------
        The :class:`PeripheralInfo` describing the memory map, or ``None`` if it has none.
        """
        if not isinstance(memory_map, MemoryMap):
            raise TypeError(f"Memory map must be an instance of MemoryMap, not {memory_map!r}")
        return _lookup_info(memory_map)

    def validate(self, *, path=()):
        """Check the local constant declarations of this peripheral.

        Parameters
        ----------
        path : tuple of :class:`MemoryMap.Name`
            Full peripheral path of this peripheral within its parent hierarchy. Optional.

        Exceptions
        ----------
        Raises :class:`ConstantError` for the first local declaration whose value cannot be
        represented using its own width and signedness. The error names the full peripheral path
        and the declaration.
        """
        self._constant_map.validate(path=tuple(path))

    def query_constants(self, *, path=None, raise_on_error=True):
        """Query constant declarations of this peripheral and its subordinates.

        The memory map is traversed through its bus windows, in the stable order in which they
        were assigned. A window whose memory map carries a :class:`PeripheralInfo` contributes the
        constants of that peripheral; the width, signedness and value of every declaration are
        read back exactly as declared. Plain resources and windows without peripheral metadata are
        skipped, so a branch that cannot provide constants never blocks the other branches.

        Parameters
        ----------
        path : tuple of :class:`MemoryMap.Name`
            If provided, only the sub-peripheral located at this path is queried; unrelated
            branches are not traversed. Optional.
        raise_on_error : bool
            If ``True`` (the default), the first invalid declaration raises :class:`ConstantError`
            localized to its full peripheral path. If ``False``, invalid declarations are collected
            instead and the valid ones are still exported.

        Return value
        ------------
        If ``raise_on_error`` is ``True``, a list of :class:`ConstantEntry` in traversal order.
        If ``raise_on_error`` is ``False``, a tuple ``(entries, errors)`` where ``entries`` is the
        list of valid :class:`ConstantEntry` and ``errors`` is the list of :class:`ConstantError`
        encountered on the invalid declarations.
        """
        if path is not None:
            path = tuple(MemoryMap.Name(part) for part in path)
        entries = []
        errors  = []
        for entry in self._iter_constants(self._memory_map, (), path or ()):
            try:
                entry.validate()
            except ConstantError as error:
                if raise_on_error:
                    raise
                errors.append(error)
            else:
                entries.append(entry)
        if raise_on_error:
            return entries
        return entries, errors

    def _iter_constants(self, memory_map, prefix, selected_path):
        # Branch selection: descend only through the windows named by ``selected_path``.
        if selected_path:
            head, *rest = selected_path
            for window, window_name, _ in memory_map.windows():
                if window_name == head:
                    sub_prefix = (*prefix, window_name)
                    yield from self._iter_constants(window, sub_prefix, tuple(rest))
                    return
            raise KeyError(MemoryMap.Name(head))

        visited = set()

        def walk(current_map, current_prefix):
            if id(current_map) in visited:
                return
            visited.add(id(current_map))

            info = _lookup_info(current_map)
            if info is not None:
                for name, constant in info.constant_map.items():
                    yield ConstantEntry(current_prefix, name, constant)

            for window, window_name, _ in current_map.windows():
                if window_name is None:
                    sub_prefix = current_prefix
                else:
                    sub_prefix = (*current_prefix, window_name)
                yield from walk(window, sub_prefix)

        yield from walk(memory_map, prefix)
