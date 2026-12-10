=============================================
 Device-position intervals, evaluated in Rocq
=============================================

This course page describes the *allowed positions* of a device with an
interval.  An interval is represented by the half-open range
``[start, start + len)``: the device may sit at any natural position at or
after ``start`` and strictly before ``start + len``.  We materialize the range
as the list ``seq start len``, so the *same* empty list can mean two very
different things, and the page keeps those two cases apart.

To build this page::

   . .\course\setenv.ps1
   .\.venv\Scripts\python.exe -m alectryon course\device_intervals.rst `
       -o course\output\device_intervals.html --coq-driver sertop

The setup script is needed because the Rocq 8.20 Windows build only resolves
its standard library through *relative* ``COQLIB`` paths when it is spawned as
a subprocess.

The shared vocabulary
=====================

We use the standard-library list constructor ``seq`` and the membership
predicate ``In``.  A range is just a pair of endpoints packaged as a list.

.. coq::

   Require Import Coq.Lists.List.
   Require Import Coq.micromega.Lia.
   Import ListNotations.

   Definition allowed_positions (start len : nat) : list nat :=
     seq start len.

The two empty ranges are not the same situation
===============================================

Both ranges below evaluate to the empty list, so looking at the *length* alone
cannot tell them apart.  They differ in why the list is empty, and the page
gives each one its own, separately queryable result.

The first range has **equal bounds**: ``[3, 3)`` is a perfectly valid interval
that simply contains no position.  Its evaluation is the empty list.

.. coq::

   (* Equal bounds: a valid, but empty, interval [3, 3). *)
   Compute allowed_positions 3 0.

   Example equal_bounds_is_empty : allowed_positions 3 0 = [].
   Proof. reflexivity. Qed.

The second range encodes an **inverted condition**: the caller asked for
positions that satisfy a lower bound strictly greater than the upper bound.
No position can ever be accepted by such a condition, and we record that
rejection explicitly rather than folding it into the generic "empty list"
comment.

.. coq::

   (* Inverted condition: asking for 9 inside [2, 6) is impossible. *)
   Example inverted_condition_rejected :
       ~ In 9 (allowed_positions 2 4).
   Proof.
     unfold allowed_positions.
     intros contra.
     apply in_seq in contra.
     lia.
   Qed.

Notice that the two examples above are *not* interchangeable: the first is an
equality about an evaluated list (the range was accepted and contains
nothing), while the second is a proof that a concrete position can never be a
member.  The annotations on each block show which one is which.

A sample with a real position
=============================

When a legal position exists, the sample displays both the original list and
the actual interval it belongs to.  Here the range ``[2, 6)`` evaluates to a
non-empty list, and the position ``3`` is shown together with the interval
that accepts it.

.. coq::

   (* The original list described by [2, 6). *)
   Compute allowed_positions 2 4.

   (* The actual interval that the legal sample 3 lives in. *)
   Example legal_sample_lives_in_its_interval :
       In 3 (allowed_positions 2 4).
   Proof.
     unfold allowed_positions.
     apply in_seq.
     lia.
   Qed.

The general membership contract
================================

Individual samples are useful, but later goals want one reusable fact.  The
kernel confirms the general statement that membership in ``seq start len`` is
equivalent to lying in the half-open interval ``[start, start + len)``.  Once
this theorem is checked, every later declaration can refer to it instead of
recomputing membership.

.. coq::

   Theorem in_interval_iff : forall start len x,
       In x (seq start len) <-> start <= x < start + len.
   Proof.
     intros. rewrite in_seq. split.
     - intros [lo hi]. lia.
     - intros bounds. split; lia.
   Qed.

A later declaration reuses the already-checked theorem.  The position ``4``
gets its membership guarantee straight from ``in_interval_iff``; nothing here
re-derives the behavior of ``seq``.

.. coq::

   Example reuse_general_contract : In 4 (allowed_positions 2 4).
   Proof.
     unfold allowed_positions.
     apply in_interval_iff.
     lia.
   Qed.

The two ends of an interval are not symmetric
=============================================

For legal samples sitting exactly on the endpoints, the interval contract
treats the two edges differently: the lower bound is *included* and the upper
bound is *excluded*.  Both blocks below target the same range ``[2, 6)``.

.. coq::

   (* Included edge: the lower bound 2 is a member of [2, 6). *)
   Example lower_bound_included : In 2 (allowed_positions 2 4).
   Proof.
     unfold allowed_positions.
     apply in_interval_iff.
     lia.
   Qed.

.. coq::

   (* Excluded edge: the upper bound 6 is not a member of [2, 6). *)
   Example upper_bound_excluded : ~ In 6 (allowed_positions 2 4).
   Proof.
     unfold allowed_positions.
     intros contra.
     apply in_interval_iff in contra.
     lia.
   Qed.

The included edge closes with a positive membership proof, while the excluded
edge closes by deriving ``False`` from an assumed membership; the rendered
goals make the contrast visible.

An unrelated missing premise cannot discharge another interval
==============================================================

A proof about one interval must use *that* interval's evidence.  Checking that
some unrelated hypothesis is absent cannot substitute for the membership fact
already obtained about a different range.  The next goal explicitly pulls in
the membership evidence for ``[2, 6)`` and finishes with it, instead of
appealing to a premise that belongs to another interval.

.. coq::

   Example only_the_right_evidence_counts :
       forall (p : nat) (irrelevant : False),
         In p (allowed_positions 2 4) ->
         2 <= p < 2 + 4.
   Proof.
     intros p irrelevant membership.
     (* The irrelevant, missing premise is deliberately ignored. *)
     clear irrelevant.
     (* This interval's membership evidence is what closes the goal. *)
     unfold allowed_positions in membership.
     apply in_interval_iff.
     exact membership.
   Qed.

Adjacent blocks keep their own intervals
========================================

A page can contain several neighboring code blocks.  Even when two blocks
happen to produce lists of the same length, each block must report the
interval it actually describes rather than borrowing its neighbor's result.
The two ranges below both have four positions, but they are different
intervals and the samples they accept are different.

.. coq::

   (* First block: the interval [10, 14). *)
   Compute allowed_positions 10 4.

   Example first_block_owns_its_interval : In 11 (allowed_positions 10 4).
   Proof.
     unfold allowed_positions. apply in_interval_iff. lia.
   Qed.

.. coq::

   (* Second block: a different interval [20, 24) of the same length. *)
   Compute allowed_positions 20 4.

   Example second_block_owns_its_interval : In 23 (allowed_positions 20 4).
   Proof.
     unfold allowed_positions. apply in_interval_iff. lia.
   Qed.

   (* The first interval does not validate the second block's sample. *)
   Example blocks_keep_separate_membership :
       ~ In 23 (allowed_positions 10 4).
   Proof.
     unfold allowed_positions. intros contra.
     apply in_interval_iff in contra. lia.
   Qed.

An invalid range still reports its diagnosis
============================================

A range that cannot be accepted keeps a visible diagnostic instead of failing
silently.  The length of an interval must be a natural number; the command
below hands the constructor a Boolean instead, so Rocq rejects the range and
reports the type error on this block while the rest of the page stays
checkable.

.. coq::

   Compute allowed_positions 2 true.

The neighboring, ordinary example is unaffected: it continues to refer to the
already-checked results above.

.. coq::

   Example ordinary_example_still_works : In 5 (allowed_positions 2 4).
   Proof.
     unfold allowed_positions. apply in_interval_iff. lia.
   Qed.
