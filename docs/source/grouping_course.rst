Grouping Course
===============

The grouping course models the greatest common divisor as the largest group
size that partitions both input numbers.  A numeric answer is accompanied by a
machine-readable grouping guarantee, proof status, terminal boundary, and a
certificate for every legal reduction.

Ordinary entry points
---------------------

Repeat the built-in canonical conclusion and boundary checks:

.. code-block:: bash

   python -m leanclient confirm
   python course.py confirm

Evaluate one pair:

.. code-block:: bash

   python -m leanclient eval 24 18 --full
   python -m leanclient.course eval 6 0

Run 300 deterministic local inputs and write compact records:

.. code-block:: bash

   python -m leanclient batch --count 300 \
       --records-out grouping-records.json \
       --output grouping-report.json \
       --strict-limits

Python API
----------

.. code-block:: python

   from leanclient.grouping_course import evaluate_grouping, run_course

   result = evaluate_grouping(24, 18)
   assert result.max_common_group_size == 6
   assert result.can_continue is True
   assert result.candidate.pair == (18, 6)

   course = run_course(24, 18)
   assert [state.pair for state in course.states] == [(24, 18), (18, 6), (6, 0)]
   assert course.final.boundary == "right_zero"
   assert course.final.can_continue is False

The explicit boundary codes are ``right_zero``, ``equal``,
``reversed_order``, ``both_zero``, and ``reducible``.  ``(0, 0)`` uses the
conventional GCD value ``0`` but has no positive maximal grouping proof.

Versioned records
-----------------

``DeclarationRegistry`` keys records by ``(version, declaration, input)``.
Old and new versions of the same declaration keep separate input ownership;
a later terminal query for another pair appends a new event without replacing
an earlier completed reduction.

The built-in 300-input batch completes well below 10 seconds.  Its compact
JSON records are about 0.25 MiB for the deterministic short-input set; the
full serializable conclusion report is also below the required 8 MiB record
budget.
