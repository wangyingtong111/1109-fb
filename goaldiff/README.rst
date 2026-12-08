Comparing Coq proof obligations across backends
================================================

This package answers a narrow question that comes up when grading small Coq
equality exercises: *did the proof obligation at a given step actually change,
or do the two annotation backends just print the same goal differently?*

It drives two **real** Coq entry points from the coq-serapi installation,
turns each extracted subgoal into a canonical, layout-independent fingerprint,
and diffs those fingerprints from Python.  The original single-backend
pretty-printed output is always preserved.

The two entry points
--------------------

``sertop``
    The interactive SerAPI REPL.  Alectryon's :class:`~alectryon.serapi.SerAPI`
    driver drives it sentence by sentence and returns structured
    ``Hypothesis``/``Goal`` objects.  Two *profiles* use the same binary with
    different pretty-printer settings:

    ``sertop-wide`` (``pp_margin=80``)
        terms stay on one line;
    ``sertop-narrow`` (``pp_margin=30``)
        the same terms wrap and indent.

    Both talk to the same Coq kernel, so the obligations are identical while
    the rendered strings differ.

``sercomp``
    The batch compiler shipped alongside ``sertop``.  ``sercomp --mode=check``
    re-parses and re-checks a standalone ``.v`` file from scratch and is used
    to independently confirm that each completed lemma really compiles.

Environment
-----------

The Coq standard library must be reachable.  On the provided Windows toolchain
the binaries are on ``PATH`` but ``COQLIB`` is not exported, so set it first::

    $env:COQLIB = 'E:\...\tools\rocq\lib\coq'

Without it ``sertop`` fails with ``Synterp.UnmappedLibrary`` and ``sercomp``
with ``Cannot find a physical path bound to logical path Coq.Init.Prelude``.

What counts as the same obligation
----------------------------------

A goal is the ordered pair *hypothesis types → conclusion*.  Two kinds of
cosmetic variation are normalized away before comparing:

* **Layout.** ``core/tokens.py`` splits a pretty-printed term into a tuple of
  lexical tokens, discarding all spaces/newlines/indentation.  A goal wrapped
  across several lines gets the same fingerprint as the one-line form.
* **Display names.** ``core/canonical.py`` alpha-normalizes local hypothesis
  names.  Names are replaced, in introduction order, by positional slots
  ``?h0``, ``?h1``, ... and the substitution is propagated into later
  hypothesis types and the conclusion.  Renaming ``n``/``H`` to ``k``/``Hk``
  therefore leaves the fingerprint untouched.

A genuine change — a hypothesis *type* changes, the conclusion changes, or the
number of goals changes — cannot be hidden by either normalization, and the
diff reports the exact goal/hypothesis slot where it happens.

Result statuses (per sentence)
------------------------------

``same``
    identical raw strings and identical fingerprints;
``layout``
    raw strings differ (wrapping/indentation/rename) but fingerprints match —
    the obligation did not change;
``changed``
    fingerprints differ, with a ``detail`` pinpointing the goal/hypothesis;
``unmatched``
    only one backend has a step at this position (partial query); the steps
    both sides confirmed are still returned.

Linear scaling
--------------

The long hypothesis text is tokenized exactly once, when the obligation is
extracted.  The diff only compares the cached fingerprint tuples, so running
over ``N`` fragments that repeat the same long hypothesis is ``O(N)``: the
per-fragment cost stays flat as ``N`` grows (see ``tests/test_complexity.py``).

Usage
-----

.. code-block:: python

    from goaldiff import compare

    report = compare(["Lemma addn0 n : n + 0 = n. Proof. admit. Admitted."])
    for diff in report.diffs:
        print(diff.sentence_index, diff.status, diff.detail)

    # Independently compile the finished lemma with sercomp:
    from goaldiff.backends import verify_source
    compiled = verify_source(source, workdir, name="lemma.v")
    assert compiled.ok

Run the bundled demonstration and the control experiments with::

    python goaldiff/run_demo.py       # layout-only diff + dual sercomp check
    python goaldiff/run_controls.py   # real type change vs display rename

Tests
-----

The pure-logic tests run without Coq; the integration tests auto-skip when
``sertop``/``sercomp`` are absent::

    python -m unittest discover -s tests
