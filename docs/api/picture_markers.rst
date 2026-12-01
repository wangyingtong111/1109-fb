.. _picture_markers_api:

Picture business markers
========================

.. currentmodule:: docx.picture_markers

When the same image bytes are embedded several times, python-docx keeps a single
image part (and, within a story part, a single relationship to it). Business markers
therefore cannot be keyed on the shared image part or on the ``r:embed`` relationship
id: two identical-byte occurrences would then share one marker.

Instead, register a marker on each insertion with the keyword-only arguments of
:meth:`docx.document.Document.add_picture` (or
:meth:`docx.text.run.Run.add_picture`):

.. code-block:: python

    doc = Document()
    material_a = doc.add_picture(
        image_stream, marker="A", note="initial", material_index=1, source="main"
    )
    material_b = doc.add_picture(
        image_stream, marker="B", note="initial", material_index=2, source="main"
    )
    material_b.note = "ready"
    doc.save("materials.docx")

The marker, stable instance id, provenance source, business material sequence number
and per-occurrence description (stored in the standard ``wp:docPr/@descr`` attribute)
live on the individual drawing occurrence. Reopening the package and looking up by
marker, saved material index or stable instance id always locates the original
embedding, regardless of later position changes. A marker that cannot be found
resolves to |None| while the other instances remain readable.


``PictureMarkers`` objects
--------------------------

.. autoclass:: PictureMarkers
   :members: get, get_all, by_material_index, by_instance_id, register, records,
             reconcile_identities


``PictureMarkerRecord`` objects
-------------------------------

.. autoclass:: PictureMarkerRecord
   :members:


Paragraph copy and cross-document append
----------------------------------------

:meth:`docx.text.paragraph.Paragraph.copy` duplicates a paragraph in place and
re-homes its picture markers. The default ``preserve_source`` policy keeps the
business marker and source lineage and the description, but assigns the new
occurrence a fresh stable instance id, drawing id and material index. The ``strip``
policy removes the business metadata from the copy.

:meth:`docx.document.Document.append_paragraph_from` appends a paragraph from this or
another document, rebinds image relationships through the normal image-reuse path so
identical bytes keep sharing one image part, and applies the same marker policies.
Pass ``source`` to record the provenance of an appended document flow; marker names
may then repeat across sources and are disambiguated with ``source``,
``material_index`` or ``instance_id``.


Policy constants
----------------

.. autodata:: MARKER_POLICY_PRESERVE_SOURCE
.. autodata:: MARKER_POLICY_STRIP
