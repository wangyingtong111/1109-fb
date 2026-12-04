.. _experiment:

==========
Experiment
==========

Experiments let several flags compete for **mutually exclusive**
bucket intervals, so a request adopts at most one candidate and the
remaining traffic stays in the control group.

Each experiment owns a set of *variants*. A variant references a flag
by name and claims a non-overlapping bucket interval ``[start, end)``
on a 0-100 scale. Ratios not covered by any variant are the normal
control group.


Reading an experiment
=====================

Readers keep calling :func:`waffle.flag_is_active` as usual. The first
read of any variant flag resolves the assignment for the whole
experiment; every later read in the same request reuses that decision,
no matter which variant is queried first::

    # A owns [0, 20), B owns [20, 45); bucket 70 is control.
    waffle.flag_is_active(request, 'flag_b')  # False
    waffle.flag_is_active(request, 'flag_a')  # False

A simple boolean check reports whether *any* candidate was adopted::

    waffle.experiment_is_active(request, 'demo')

Every decision is recorded as an
:class:`~waffle.models.AssignmentReceipt` on
``request.waffle_experiments``. The receipt captures the bucket, the
chosen variant (or ``None``), the reason (``assigned``, ``control``,
``variant_unavailable``, ``no_valid_candidate``, ``missing``) and a
snapshot of the ratio configuration used, so a decision can be
verified even after the configuration changes::

    receipt = waffle.get_experiment_receipt(request, 'demo')
    receipt.variant, receipt.reason, receipt.variants


Semantics
=========

* The assignment is resolved at most once per request and experiment;
  configuration changes mid-request do not affect the current visit,
  only the next one.
* Buckets are deterministic per experiment and per user/session, so
  different experiments bucket the same user independently and never
  reuse each other's result.
* A flag may be claimed by at most one experiment, so a result is
  never handed to another activity based on query order.
* A variant can be temporarily disabled. Buckets it owns then adopt
  *no* candidate explicitly; they are never transferred to another
  variant.
* Flags that do not participate in an experiment are completely
  unaffected, including their independent percentage rollout.


Configuration
=============

Experiments are edited in the Django admin with inline variants.
Saving validates the whole configuration before it is switched over
atomically:

* overlapping ratio intervals are rejected,
* a configuration without any valid (enabled) candidate is rejected,
* variants referencing a missing flag (a cancelled dependency) are
  rejected.


Testing locally
===============

A fixed bucket can be forced without real traffic, either per
request::

    request.waffle_bucket = 36

or with the ``override_experiment_bucket`` test helper::

    from waffle.testutils import override_experiment_bucket

    with override_experiment_bucket(36):
        assert waffle.flag_is_active(request, 'flag_b')
