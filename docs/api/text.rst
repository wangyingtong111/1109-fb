
.. _text_api:

Text-related objects
====================


|Paragraph| objects
-------------------

.. autoclass:: docx.text.paragraph.Paragraph()
   :members:


|ParagraphFormat| objects
-------------------------

.. autoclass:: docx.text.parfmt.ParagraphFormat()
   :members:


Fragment replacement
--------------------

Run-aware, formatting-preserving replacement of literal placeholders and text
fragments. The :class:`~docx.text.paragraph.Paragraph` and
:class:`~docx.document.Document` methods are the primary entry points; this
module provides the policy, error types and planning engine.

.. automodule:: docx.text.replacement
   :members:


|Hyperlink| objects
-------------------

.. autoclass:: docx.text.hyperlink.Hyperlink()
   :members:


|Run| objects
-------------

.. autoclass:: docx.text.run.Run()
   :members:


|Font| objects
--------------

.. autoclass:: docx.text.run.Font()
   :members:


|RenderedPageBreak| objects
---------------------------

.. autoclass:: docx.text.pagebreak.RenderedPageBreak()
   :members:


|TabStop| objects
-----------------

.. autoclass:: docx.text.tabstops.TabStop()
   :members:


|TabStops| objects
------------------

.. autoclass:: docx.text.tabstops.TabStops()
   :members: clear_all

   .. automethod:: docx.text.tabstops.TabStops.add_tab_stop(position, alignment=WD_TAB_ALIGNMENT.LEFT, leader=WD_TAB_LEADER.SPACES)
