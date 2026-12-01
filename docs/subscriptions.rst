
Interval-Aware Subscriptions and Notification Receipts
=======================================================

The follow helpers described in :doc:`follow` answer a simple question --
"is this user currently following that object?" -- and ``unfollow`` deletes
the relationship.  That is convenient for a live dashboard, but it cannot
answer audit questions such as *why did this user receive this notification
last April?*

The interval-aware subscription API in :mod:`actstream.subscriptions` keeps
the full history of a relationship and treats time as two independent axes.

* **Valid time** (``started_at`` / ``ended_at``) is the business interval
  during which the subscription is in effect.  It decides whether an
  :class:`~actstream.models.Action` belongs to a user's personal feed.
* **Transaction time** (``recorded_at`` / ``superseded_at``) records when the
  system learned about the relationship.  It is append-only, so reconstructing
  a past point in time always reproduces what was known then.

Only actions that happen *after* a subscription becomes effective are
delivered.  Old material is still available through a separate read-only
archive, and switching between the two entries never modifies a relationship.

Effective intervals
-------------------

Subscriptions are opened and closed instead of being created and deleted::

    from datetime import datetime
    from actstream import subscriptions

    # March: start following zone A. May: start following zone B.
    subscriptions.subscribe(request.user, zone_a, started_at=datetime(2026, 3, 1))
    subscriptions.subscribe(request.user, zone_b, started_at=datetime(2026, 5, 1))

    # June: stop following B, then follow it again in July.
    subscriptions.unsubscribe(request.user, zone_b, ended_at=datetime(2026, 6, 1))
    subscriptions.subscribe(request.user, zone_b, started_at=datetime(2026, 7, 1))

Each call to ``subscribe`` opens a new :class:`~actstream.models.Subscription`
interval and each ``unsubscribe`` closes the active one by stamping
``ended_at``.  Re-subscribing never reopens an old interval, so the
un-subscribed gap is preserved and is never back-filled.

Personal feed versus full history
---------------------------------

Two distinct read-only entry points are provided.

``subscriptions.personal_stream(user)``
    Returns only actions whose business timestamp (``Action.timestamp``)
    falls inside one of the user's effective intervals.  An April update from
    a zone first followed in May is excluded.

``subscriptions.full_history_stream(user)``
    Returns every action on any object the user has *ever* subscribed to,
    ignoring intervals.  Old material stays browsable here.  This view never
    writes anything.

The same distinction is exposed through read-only URLs:
``actstream_subscription_feed`` for the personal feed and
``actstream_subscription_history`` for the archive.  Browsing either URL
leaves every subscription untouched.

Notification receipts
---------------------

``subscriptions.deliver(user, action)`` writes an immutable
:class:`~actstream.models.Notification` receipt when the action currently
qualifies.  The receipt stores:

* ``action_timestamp`` -- when the action actually happened, and
* ``delivered_at`` -- when the notification was sent, and
* ``sources`` -- a snapshot of *every* subscription interval that matched,
  including each interval's then-effective ``started_at`` / ``ended_at``.

When two subscriptions overlap and both match, the (user, action) uniqueness
constraint guarantees the action is still delivered exactly once while both
ranges are recorded in ``sources``.  Use
``subscriptions.deliver_pending(user)`` to process all qualifying actions that
do not yet have a receipt; calling it repeatedly is idempotent.

Because a receipt is never updated, changing settings later does not rewrite
confirmed attribution.  The receipt view ``actstream_subscription_receipt``
lets a reviewer read back the original explanation at any time.

Send time versus effective time
-------------------------------

Delivery and qualification deliberately use different clocks.

* Whether an action qualifies is decided from **when it happened**
  (``Action.timestamp``) against the subscription's valid-time interval.
* When the notification is actually sent is recorded separately as
  ``delivered_at``.

An action that is registered late still lands in the interval in which it
occurred, because matching ignores the registration clock.  For example, an
action that happened in May but is only entered in July is still attributed to
the May interval.

Reconstructing a past point in time
------------------------------------

Two optional arguments reconstruct history.

``moment``
    Evaluates actions against the subscriptions that were effective at this
    business instant::

        subscriptions.personal_stream(user, moment=datetime(2026, 4, 1))

``as_of``
    Additionally restricts to rows the system already knew about by this
    system (transaction) time, using ``recorded_at`` / ``superseded_at``::

        subscriptions.personal_stream(user, as_of=datetime(2026, 3, 20))

Moving a subscription's start with ``subscriptions.change_start`` only affects
future matching; receipts already delivered keep their own snapshots, so
history is never retroactively rewritten.
