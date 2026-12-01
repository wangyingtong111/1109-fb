
.. _shape_api:

Shape-related objects
=====================

.. currentmodule:: docx.shape


|InlineShapes| objects
----------------------

.. autoclass:: InlineShapes
   :members:
   :exclude-members: add_picture


|InlineShape| objects
---------------------

The ``width`` and ``height`` property of |InlineShape| provide a length object
that is an instance of |Length|. These instances behave like an int, but also
have built-in units conversion properties, e.g.::

    >>> inline_shape.height
    914400
    >>> inline_shape.height.inches
    1.0

.. autoclass:: InlineShape
   :members: height, type, width, marker, business_marker, instance_id, marker_source, source, material_index, note, description, is_business_marked, remove


Business picture markers
------------------------

Each picture *occurrence* (the ``<wp:inline>``/``<wp:docPr>`` element) can carry an
independent business marker even when several occurrences share the same image part
and relationship id. The marker metadata is stored on the drawing node itself, so it
survives save/reload and stays bound to the occurrence when other pictures are
inserted, deleted or the paragraph is copied. See :ref:`picture_markers_api` for the
registry and record objects.
