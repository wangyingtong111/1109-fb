Generic helpers
===============

Forms
-----

.. automodule:: localflavor.generic.forms
    :members:

Ambiguous date input
--------------------

If more than one configured date format can parse the same numeric input to
different dates, the generic date fields raise ``AmbiguousDateError`` with all
candidates instead of taking the first match. Select a format explicitly,
prefer a day/month order, or associate a source with a format::

    from localflavor.generic.forms import DateField

    formats = ('%d/%m/%Y', '%m/%d/%Y')
    field = DateField(input_formats=formats, preferred_format='day-first')
    field.clean('02/03/2025')  # 2025-03-02
    field.last_resolution.input_format  # '%d/%m/%Y'

``format_sources={'handover': '%d/%m/%Y'}`` can be used when the format comes
from a named source. A ``DateResolution`` (or its ``as_dict()`` form) can be
saved with a confirmed record and passed back later. This keeps the original
format provenance even if the field's current allowed formats change.

.. automodule:: localflavor.generic.dates
    :members:

Models
------

.. automodule:: localflavor.generic.models
    :members:

Validators
----------

.. automodule:: localflavor.generic.validators
    :members:

.. versionadded:: 1.1

Data
----

.. autodata:: localflavor.generic.countries.iso_3166.ISO_3166_1_ALPHA2_COUNTRY_CODES
.. autodata:: localflavor.generic.countries.sepa.IBAN_SEPA_COUNTRIES
