Generic helpers
===============

Forms
-----

.. automodule:: localflavor.generic.forms
    :members:

Models
------

.. automodule:: localflavor.generic.models
    :members:

Regional postal codes
---------------------

``localflavor.generic.postal`` combines the country-specific postal-code
fields while keeping the decision that was made when an address was entered.
A decision stores the selected region, the literal input, the normalised
value and the rule version.  Editing notes or other address fields does not
re-run an old decision, and a different application default never rewrites it.

.. code-block:: python

    from localflavor.generic.postal import AddressApplication, make_address

    recipient = make_address('recipient', 'CA', 'k1a0b1')
    sender = make_address('sender', 'US', '10001')
    application = AddressApplication(recipient, sender, notes='leave at door')

    # This keeps the CA decision and only changes the note.
    application.update_notes('call on arrival')

    # Switching the region without replacing the postal code is rejected.
    application.submit({'recipient': {'region': 'US'}})

The returned ``SubmissionResult`` contains the before/after snapshots, the
per-point errors, review decisions for regions without a registered rule, and
the points whose region was explicitly changed.  A failed submission does not
write any address or note.  ``result.reused`` explains which old decisions and
detail fields were carried forward.  ``AddressBook.update_notes()`` returns one
row per application with a ``rule_changed`` flag.

Use :class:`~localflavor.generic.postal.RegionalPostalCodeField` when a form
field is all that is needed.  Its ``last_decision`` attribute exposes the full
decision after cleaning.

.. automodule:: localflavor.generic.postal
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
