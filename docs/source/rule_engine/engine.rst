:mod:`engine`
=============

.. module:: rule_engine.engine
   :synopsis:

This module contains the primary externally facing API for the package.

Functions
---------

.. autofunction:: resolve_attribute

.. autofunction:: resolve_item

.. autofunction:: type_resolver_from_dataclass

.. autofunction:: type_resolver_from_dict

.. autofunction:: type_resolver_from_sqlalchemy

Classes
-------

.. autoclass:: Chain
   :members:
   :show-inheritance:
   :special-members: __init__
   :undoc-members:

.. autoclass:: SymbolView
   :members:
   :show-inheritance:
   :special-members: __init__
   :undoc-members:

.. autoclass:: FieldBinding
   :members:
   :show-inheritance:

.. autoclass:: ResolutionTrace
   :members:
   :show-inheritance:

.. autoclass:: ChainEntry
   :members:
   :show-inheritance:

.. autoclass:: Context
   :members:
   :show-inheritance:
   :special-members: __init__
   :undoc-members:

.. autoclass:: Rule
   :members:
   :show-inheritance:
   :special-members: __init__
   :undoc-members:
