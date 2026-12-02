.. _usage-json:

=====================
Waffle Status as JSON
=====================

Although :doc:`WaffleJS<javascript>` returns the status of all
:ref:`flags <types-flag>`, :ref:`switches <types-switch>`, and
:ref:`samples <types-sample>`, it does so by exposing a Javascript
object, rather than returning the data in a directly consumable format.

In cases where a directly consumable format is preferable,
Waffle also exposes this data as JSON via the ``waffle_status`` view.


Using the view
--------------

Using the ``waffle_status`` view requires adding Waffle to your URL
configuration. For example, in your ``ROOT_URLCONF``::

    urlpatterns = patterns('',
        (r'^', include('waffle.urls')),
    )

This adds a route called ``waffle_status``, which will return the current
status of each flag, switch, and sample as JSON, with the following structure:

.. code-block:: json

    {
        "flags": {
            "flag_active": {
                "id": 1,
                "name": "flag_active",
                "is_active": true,
                "last_modified": "2020-01-01T12:00:00.000"
            },
            "flag_inactive": {
                "id": 2,
                "name": "flag_inactive",
                "is_active": false,
                "last_modified": "2020-01-01T12:00:00.000"
            }
        },
        "switches": {
            "switch_active": {
                "id": 3,
                "name": "switch_active",
                "is_active": true,
                "last_modified": "2020-01-01T12:00:00.000"
            },
            "switch_inactive": {
                "id": 4,
                "name": "switch_inactive",
                "is_active": false,
                "last_modified": "2020-01-01T12:00:00.000"
            }
        },
        "samples": {
            "sample_active": {
                "id": 5,
                "name": "sample_active",
                "is_active": true,
                "last_modified": "2020-01-01T12:00:00.000"
            },
            "sample_inactive": {
                "id": 6,
                "name": "sample_inactive",
                "is_active": false,
                "last_modified": "2020-01-01T12:00:00.000"
            }
        }
    }

Each entry carries both the ``name`` that was looked up and the persistent
``id`` of the underlying record. After a rename this makes it possible to
confirm that an old client has migrated: the old name stops appearing while the
same record identity keeps being served under its new name.
