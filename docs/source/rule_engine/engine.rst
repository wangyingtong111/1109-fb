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

.. autoclass:: RuleResult
   :members:
   :show-inheritance:

.. autoclass:: MissingReason
   :members:
   :show-inheritance:

.. autoclass:: AccessTrace
   :members:
   :show-inheritance:

.. autoclass:: Verdict
   :members:
   :show-inheritance:
