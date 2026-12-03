
Base API
========

.. currentmodule:: pint


These are the classes, exceptions and functions that you will most likely use.


Most important classes
----------------------

.. autoclass:: UnitRegistry
    :members:
    :exclude-members: Quantity, Unit, Measurement, Group, Context, System

.. autoclass:: Quantity
    :members:
    :inherited-members:

.. autoclass:: Unit
    :members:
    :inherited-members:

.. autoclass:: Measurement
    :members:
    :inherited-members:

.. autoclass:: UnitSelection
    :members:

.. autoclass:: SelectedValue
    :members:

.. autoclass:: UnitField
    :members:

.. autoclass:: UnitPrecision
    :members:

Exceptions and warnings
-----------------------

.. autoexception:: PintError
    :members:

.. autoexception:: DefinitionSyntaxError
    :members:

.. autoexception:: LogarithmicUnitCalculusError
    :members:

.. autoexception:: DimensionalityError
    :members:

.. autoexception:: OffsetUnitCalculusError
    :members:

.. autoexception:: RedefinitionError
    :members:

.. autoexception:: UndefinedUnitError
    :members:

.. autoexception:: UnitStrippedWarning
    :members:

.. autoexception:: UnitSelectionError
    :members:

.. autoexception:: NoCommonUnitError
    :members:


Sharing registry among packages
-------------------------------

.. autofunction:: get_application_registry
.. autofunction:: set_application_registry

Other functions
---------------

.. autofunction:: formatter
.. autofunction:: register_unit_format
.. autofunction:: select_units
.. autofunction:: pi_theorem
.. autoclass:: Context
