
Serialization
=============

In order to dump a **Quantity** to disk, store it in a database or
transmit it over the wire you need to be able to serialize and then
deserialize the object.

The easiest way to do this is by converting the quantity to a string:

.. doctest::

   >>> import pint
   >>> ureg = pint.UnitRegistry()
   >>> duration = 24.2 * ureg.years
   >>> duration
   <Quantity(24.2, 'year')>
   >>> serialized = str(duration)
   >>> print(serialized)
   24.2 year

Remember that you can easily control the number of digits in the representation
as shown in :ref:`sec-string-formatting`.

You dump/store/transmit the content of serialized ('24.2 year'). When you want
to recover it in another process/machine, you just:

.. doctest::

   >>> import pint
   >>> ureg = pint.UnitRegistry()
   >>> duration = ureg('24.2 year')
   >>> print(duration)
   24.2 year

Notice that the serialized quantity is likely to be parsed in **another** registry
as shown in this example. Pint Quantities do not exist on their own but they are
always related to a **UnitRegistry**. Everything will work as expected if both registries,
are compatible (e.g. they were created using the same definition file). However, things
could go wrong if the registries are incompatible. For example, **year** could not be
defined in the target registry. Or what is even worse, it could be defined in a different
way. Always have to keep in mind that the interpretation and conversion of Quantities are
UnitRegistry dependent.

In certain cases, you want a binary representation of the data. Python's standard algorithm
for serialization is called Pickle_. Pint quantities implement the magic `__reduce__`
method and therefore can be *Pickled* and *Unpickled*. However, you have to bear in mind, that
the **application registry** is used for unpickling and this might be different from the one
that was used during pickling.

By default, the application registry is one initialized with :file:`defaults_en.txt`; in
other words, the same as what you get when creating a :class:`pint.UnitRegistry` without
arguments and without adding any definitions afterwards.

If your application is fine just using :file:`defaults_en.txt`, you don't need to worry
further.

If your application needs a single, global registry with custom definitions, you must
make sure that it is registered using :func:`pint.set_application_registry` before
unpickling anything. You may use :func:`pint.get_application_registry` to get the
current instance of the application registry.

Finally, if you need multiple custom registries, it's impossible to correctly unpickle
:class:`pint.Quantity` or :class:`pint.Unit` objects.The best way is to create a tuple
with the magnitude and the units:

.. doctest::

    >>> to_serialize = duration.to_tuple()
    >>> print(to_serialize)
    (24.2, (('year', 1),))

And then you can just pickle that:

.. doctest::

    >>> import pickle
    >>> serialized = pickle.dumps(to_serialize, -1)

To unpickle, just

.. doctest::

    >>> loaded = pickle.loads(serialized)
    >>> ureg.Quantity.from_tuple(loaded)
    <Quantity(24.2, 'year')>

(To pickle to and from a file just use the dump and load method as described in _Pickle)

You can use the same mechanism with any serialization protocol, not only with binary ones.
(In fact, version 0 of the Pickle protocol is ASCII). Other common serialization protocols/packages
are json_, yaml_, shelve_, hdf5_ (or via PyTables_) and dill_.
Notice that not all of these packages will serialize properly the magnitude (which can be any
numerical type such as `numpy.ndarray`).

Versioned records
-----------------

The tuple described above only stores the magnitude and the unit **names**.
When the archive is read back by a machine whose registry defines a same-named
unit differently (for example a workstation where ``line_unit`` is ``2 * meter``
and another where it is ``4 * meter``), the value is silently reinterpreted.

For cases where the archived value must remain auditable, Pint provides an
opt-in, versioned save protocol in :mod:`pint.serialization`. Instead of a
bare tuple, the quantity is saved together with a snapshot of the exact unit
definitions (and their transitive dependencies) taken from the registry at
save time, plus a fingerprint identifying that definition version:

.. doctest::

    >>> import pint
    >>> from pint import serialization
    >>> ureg = pint.UnitRegistry()
    >>> ureg.define("line_unit = 2 * meter")
    >>> record = serialization.dump_quantity(3 * ureg.line_unit, registry_label="station-a")

The record is a plain dict of builtin types, so it can be pickled or stored as
JSON just like the tuple. Replaying it never applies the machine's
definitions silently; it returns a receipt describing what happened:

.. doctest::

    >>> other = pint.UnitRegistry()
    >>> other.define("line_unit = 4 * meter")
    >>> receipt = serialization.load_record(record, registry=other)
    >>> receipt.status
    <LoadStatus.PRESERVED: 'preserved'>
    >>> receipt.quantity
    <Quantity(6, 'meter')>

The recorded business value (6 meter) is preserved and the discrepancy is
reported in ``receipt.differences``. Adopting the new definitions is always an
explicit decision, and the resulting receipt says so and links to the previous
conclusion so both can be reviewed:

.. doctest::

    >>> migrated = receipt.reinterpret(other)
    >>> migrated.status
    <LoadStatus.REINTERPRETED: 'reinterpreted'>
    >>> migrated.quantity
    <Quantity(3, 'line_unit')>
    >>> migrated.previous.root_magnitude
    6

When no registry is given (or a required definition is missing from the
snapshot), the receipt keeps the original magnitude and unit names for review
without converting anything. Use :func:`pint.serialization.load_records` to
replay a sequence of records: each record is checked against its own snapshot
identity, a failing record yields an ``ERROR`` receipt without affecting the
others, and plain unversioned tuples are still accepted.

Using the serialize_ package you can load and read from multiple formats:

.. doctest::
    :skipif: not_installed['serialize']

    >>> from serialize import dump, load, register_class
    >>> register_class(ureg.Quantity, ureg.Quantity.to_tuple, ureg.Quantity.from_tuple)
    >>> dump(duration, 'output.yaml')
    >>> r = load('output.yaml')

(Check out the serialize_ docs for more information)


.. _serialize: https://github.com/hgrecco/serialize
.. _Pickle: http://docs.python.org/3/library/pickle.html
.. _json: http://docs.python.org/3/library/json.html
.. _yaml: http://pyyaml.org/
.. _shelve: http://docs.python.org/3.6/library/shelve.html
.. _hdf5: http://www.h5py.org/
.. _PyTables: http://www.pytables.org
.. _dill: https://pypi.python.org/pypi/dill
